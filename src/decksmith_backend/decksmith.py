import os

import psycopg
from flask import Flask, g, jsonify, request
from flask_cors import CORS
from waitress import serve

from .auth import configure_sessions, login_required, register_auth_routes, verify_google_token
from .autotag import ScryfallError
from .bracket import calculate_bracket
from .game_changers import game_changers
from .spellbook import DeckEntry, SpellbookError, find_my_combos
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
    get_card_names_by_ids,
    search_cards,
)

HOST = os.environ.get("DECKSMITH_HOST", "0.0.0.0")
PORT = int(os.environ.get("DECKSMITH_PORT", "8080"))
# Comma-separated list of allowed origins, e.g. "http://localhost:5173,https://decksmith.example".
CORS_ORIGINS = os.environ.get("DECKSMITH_CORS_ORIGINS", "*")


def error(status: int, code: str, details: str):
    return jsonify({"error": code, "details": details}), status


class DeckRequestError(ValueError):
    pass


def parse_deck_entries(raw, field: str) -> list[DeckEntry]:
    """Read a list of cards given as names, or as objects with a "name" or
    "scryfall_id" and an optional "quantity"."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise DeckRequestError(f"'{field}' must be a list")

    entries: list[DeckEntry] = []
    ids_to_resolve: list[tuple[int, str]] = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            raise DeckRequestError(f"'{field}[{i}]' must be a card name or an object")
        quantity = item.get("quantity", 1)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise DeckRequestError(f"'{field}[{i}].quantity' must be a positive integer")
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            entries.append(DeckEntry(name=name.strip(), quantity=quantity))
        elif isinstance(item.get("scryfall_id"), str):
            ids_to_resolve.append((len(entries), item["scryfall_id"]))
            entries.append(DeckEntry(name="", quantity=quantity))
        else:
            raise DeckRequestError(f"'{field}[{i}]' needs a 'name' or a 'scryfall_id'")

    if ids_to_resolve:
        names = get_card_names_by_ids([scryfall_id for _, scryfall_id in ids_to_resolve])
        missing = [scryfall_id for _, scryfall_id in ids_to_resolve if scryfall_id not in names]
        if missing:
            raise DeckRequestError(f"Unknown Scryfall ids in '{field}': {', '.join(missing)}")
        for index, scryfall_id in ids_to_resolve:
            entries[index].name = names[scryfall_id]
    return entries


def parse_deck_request(body) -> tuple[list[DeckEntry], list[DeckEntry]]:
    if not isinstance(body, dict):
        raise DeckRequestError("Request body must be a JSON object")
    commanders = parse_deck_entries(body.get("commanders"), "commanders")
    main = parse_deck_entries(body.get("cards"), "cards")
    if not commanders and not main:
        raise DeckRequestError("Provide at least one card in 'commanders' or 'cards'")
    return commanders, main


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

        @self.app.route("/api/gamechangers")
        def list_game_changers():
            refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
            try:
                cards = game_changers.all(force_refresh=refresh)
            except Exception as e:
                print(f"Game Changer fetch error: {e}")
                return error(502, "scryfall_unavailable", "Could not fetch Game Changers from Scryfall.")
            return jsonify({"count": len(cards), "cards": [gc.to_dict() for gc in cards]})

        @self.app.route("/api/deck/combos", methods=["POST"])
        def deck_combos():
            try:
                commanders, main = parse_deck_request(request.get_json(silent=True))
                combos = find_my_combos(commanders, main)
            except DeckRequestError as e:
                return error(400, "invalid_request", str(e))
            except SpellbookError as e:
                print(f"Commander Spellbook error: {e}")
                return error(502, "spellbook_unavailable", "Could not reach Commander Spellbook.")
            except Exception as e:
                print(f"Combo lookup error: {e}")
                return error(502, "combo_lookup_failed", "Could not look up the deck's combos.")
            two_card = [c for c in combos if c.is_two_card and c.is_infinite]
            return jsonify({
                "two_card_infinite_combos": [c.to_dict() for c in two_card],
                "combos": [c.to_dict() for c in combos],
            })

        @self.app.route("/api/deck/bracket", methods=["POST"])
        def deck_bracket():
            try:
                commanders, main = parse_deck_request(request.get_json(silent=True))
                report = calculate_bracket(commanders, main)
            except DeckRequestError as e:
                return error(400, "invalid_request", str(e))
            except Exception as e:
                print(f"Bracket calculation error: {e}")
                return error(502, "bracket_failed", "Could not calculate the deck's bracket.")
            return jsonify(report)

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
