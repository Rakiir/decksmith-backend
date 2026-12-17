import os

from flask import Flask, jsonify, request
from flask_cors import CORS
from waitress import serve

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

    def __init__(self):
        self.app = Flask(__name__)
        origins = "*" if CORS_ORIGINS.strip() == "*" else [o.strip() for o in CORS_ORIGINS.split(",") if o.strip()]
        CORS(self.app, resources={r"/api/*": {"origins": origins}})
        self.register_routes()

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
