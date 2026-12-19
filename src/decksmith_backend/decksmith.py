import os

import psycopg
from flask import Flask, g, jsonify, request
from flask_cors import CORS
from waitress import serve

from .auth import configure_sessions, login_required, register_auth_routes, verify_google_token
from .autotag import ScryfallError
from .db import Database
from .decks import DeckNotFound, DeckStore, ValidationError
from .users import UserStore
from .scryfall import (
    CardNotFound,
    InvalidSearch,
    ScryfallUnavailable,
    autocomplete,
    get_card_by_name_exact,
    get_card_by_name_fuzzy,
    get_card_by_set,
    search_cards,
)

HOST = os.environ.get("DECKSMITH_HOST", "0.0.0.0")
PORT = int(os.environ.get("DECKSMITH_PORT", "8080"))
# Comma-separated list of allowed origins, e.g. "http://localhost:5173,https://decksmith.example".
CORS_ORIGINS = os.environ.get("DECKSMITH_CORS_ORIGINS", "*")


def error(status: int, code: str, details: str):
    return jsonify({"error": code, "details": details}), status


class Decksmith:

    def __init__(self, store: DeckStore | None = None, users: UserStore | None = None,
                 google_verifier=verify_google_token):
        self.store = store or DeckStore(Database())
        self.users = users or UserStore(self.store.db)
        self.app = Flask(__name__)
        configure_sessions(self.app)
        origins = "*" if CORS_ORIGINS.strip() == "*" else [o.strip() for o in CORS_ORIGINS.split(",") if o.strip()]
        CORS(self.app, resources={r"/api/*": {"origins": origins}})
        self.register_routes()
        register_auth_routes(self.app, self.users, google_verifier)

    def register_routes(self):
        print("Registering Routes...")

        @self.app.errorhandler(CardNotFound)
        def card_not_found(e):
            return error(404, "not_found", str(e) or "No card found.")

        @self.app.errorhandler(InvalidSearch)
        def invalid_search(e):
            return error(400, "invalid_query", str(e))

        @self.app.errorhandler(ScryfallUnavailable)
        def scryfall_unavailable(e):
            return error(502, "scryfall_unavailable", str(e))

        @self.app.route("/")
        def home():
            return "Decksmith Backend Running!"

        @self.app.route("/api/health")
        def health():
            return jsonify({"status": "ok"})

        @self.app.route("/api/card/code/<set>/<number>")
        def set_number(set, number):
            return jsonify(get_card_by_set(set, number))

        @self.app.route("/api/card/fuzzy/<name>")
        def name_fuzzy(name):
            return jsonify(get_card_by_name_fuzzy(name))

        @self.app.route("/api/card/exact/<name>")
        def name_exact(name):
            return jsonify(get_card_by_name_exact(name))

        @self.app.route("/api/search")
        def card_search():
            query = request.args.get("q", "").strip()
            if not query:
                return error(400, "invalid_query", "Query parameter 'q' is required.")
            page = request.args.get("page", 1, type=int)
            if page is None or page < 1:
                return error(400, "invalid_query", "Query parameter 'page' must be a positive integer.")
            options = {k: v for k, v in request.args.items() if k not in ("q", "page")}
            return jsonify(search_cards(query, page=page, **options))

        @self.app.route("/api/search/autocomplete")
        def card_autocomplete():
            query = request.args.get("q", "")
            suggestions = autocomplete(query)
            return jsonify(suggestions)

        self.register_deck_routes()

    def register_deck_routes(self):
        store = self.store

        def body():
            return request.get_json(silent=True)

        @self.app.errorhandler(DeckNotFound)
        def not_found(e):
            return error(404, "not_found", str(e))

        @self.app.errorhandler(ValidationError)
        def bad_request(e):
            return error(400, "invalid_request", str(e))

        @self.app.errorhandler(ScryfallError)
        def autotag_failed(e):
            return error(502, "scryfall_unavailable", f"Auto-tagging failed: {e}")

        @self.app.errorhandler(psycopg.OperationalError)
        @self.app.errorhandler(psycopg.errors.UndefinedTable)
        def database_unavailable(e):
            print(f"Database error: {e}")
            return error(503, "database_unavailable", "could not reach the deck database")

        @self.app.get("/api/decks")
        @login_required
        def list_decks():
            return jsonify(store.list_decks(g.user_id, request.args.get("format") or None))

        @self.app.post("/api/decks")
        @login_required
        def create_deck():
            return jsonify(store.create_deck(g.user_id, body())), 201

        @self.app.get("/api/decks/<int:deck_id>")
        @login_required
        def get_deck(deck_id):
            return jsonify(store.get_deck(g.user_id, deck_id))

        @self.app.patch("/api/decks/<int:deck_id>")
        @login_required
        def update_deck(deck_id):
            return jsonify(store.update_deck(g.user_id, deck_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>")
        @login_required
        def delete_deck(deck_id):
            store.delete_deck(g.user_id, deck_id)
            return "", 204

        @self.app.get("/api/decks/<int:deck_id>/cards")
        @login_required
        def list_cards(deck_id):
            return jsonify(store.list_cards(g.user_id, deck_id))

        @self.app.put("/api/decks/<int:deck_id>/cards")
        @login_required
        def replace_cards(deck_id):
            return jsonify(store.replace_cards(g.user_id, deck_id, body()))

        @self.app.put("/api/decks/<int:deck_id>/cards/<scryfall_id>")
        @login_required
        def set_card(deck_id, scryfall_id):
            return jsonify(store.set_card(g.user_id, deck_id, scryfall_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>/cards/<scryfall_id>")
        @login_required
        def remove_card(deck_id, scryfall_id):
            store.remove_card(g.user_id, deck_id, scryfall_id, request.args.get("board"))
            return "", 204

        @self.app.get("/api/decks/<int:deck_id>/tags")
        @login_required
        def list_tags(deck_id):
            return jsonify(store.list_tags(g.user_id, deck_id))

        @self.app.post("/api/decks/<int:deck_id>/tags")
        @login_required
        def create_tag(deck_id):
            tag, created = store.create_tag(g.user_id, deck_id, body())
            return jsonify(tag), (201 if created else 200)

        @self.app.patch("/api/decks/<int:deck_id>/tags/<tag_id>")
        @login_required
        def rename_tag(deck_id, tag_id):
            return jsonify(store.rename_tag(g.user_id, deck_id, tag_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>/tags/<tag_id>")
        @login_required
        def delete_tag(deck_id, tag_id):
            store.delete_tag(g.user_id, deck_id, tag_id)
            return "", 204

        @self.app.post("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags")
        @login_required
        def tag_card_by_name(deck_id, scryfall_id):
            return jsonify(store.tag_card(g.user_id, deck_id, scryfall_id, data=body()))

        @self.app.put("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags/<tag_id>")
        @login_required
        def tag_card(deck_id, scryfall_id, tag_id):
            return jsonify(store.tag_card(g.user_id, deck_id, scryfall_id, tag_id=tag_id))

        @self.app.delete("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags/<tag_id>")
        @login_required
        def untag_card(deck_id, scryfall_id, tag_id):
            return jsonify(store.untag_card(g.user_id, deck_id, scryfall_id, tag_id))

        @self.app.post("/api/decks/<int:deck_id>/autotag")
        @login_required
        def autotag(deck_id):
            return jsonify(store.autotag(g.user_id, deck_id, body()))

    def run_dev(self):
        print(f"Starting Decksmith Backend in Dev Mode on {HOST}:{PORT}!")
        self.app.run(
            host=HOST,
            port=PORT,
            debug=True
        )

    def run_prod(self):
        print(f"Starting Decksmith Backend in Production Mode on {HOST}:{PORT}!")
        serve(
            self.app,
            host=HOST,
            port=PORT,
            threads=4
        )
