import psycopg
from flask import Flask, jsonify, request
from waitress import serve

from .autotag import ScryfallError
from .db import Database
from .decks import DeckNotFound, DeckStore, ValidationError
from .scryfall import autocomplete, get_card_by_name_exact, get_card_by_name_fuzzy, get_card_by_set

class Decksmith:

    def __init__(self, store: DeckStore | None = None):
        self.store = store or DeckStore(Database())
        self.app = Flask(__name__)
        self.register_routes()

    def register_routes(self):
        print("Registering Routes...")
        self.app = Flask(__name__)

        @self.app.route("/")
        def home():
            return "Decksmith Backend Running!"

        @self.app.route("/api/card/code/<set>/<number>")
        def set_number(set, number):
            return get_card_by_set(set, number)

        @self.app.route("/api/card/fuzzy/<name>")
        def name_fuzzy(name):
            return get_card_by_name_fuzzy(name)
        
        @self.app.route("/api/card/exact/<name>")
        def name_exact(name):
            return get_card_by_name_exact(name)
        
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
            return jsonify(error=str(e)), 404

        @self.app.errorhandler(ValidationError)
        def bad_request(e):
            return jsonify(error=str(e)), 400

        @self.app.errorhandler(ScryfallError)
        def scryfall_unavailable(e):
            return jsonify(error=f"auto-tagging failed: {e}"), 502

        @self.app.errorhandler(psycopg.OperationalError)
        @self.app.errorhandler(psycopg.errors.UndefinedTable)
        def database_unavailable(e):
            print(f"Database error: {e}")
            return jsonify(error="database unavailable"), 503

        @self.app.get("/api/decks")
        def list_decks():
            return jsonify(store.list_decks())

        @self.app.post("/api/decks")
        def create_deck():
            return jsonify(store.create_deck(body())), 201

        @self.app.get("/api/decks/<int:deck_id>")
        def get_deck(deck_id):
            return jsonify(store.get_deck(deck_id))

        @self.app.patch("/api/decks/<int:deck_id>")
        def update_deck(deck_id):
            return jsonify(store.update_deck(deck_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>")
        def delete_deck(deck_id):
            store.delete_deck(deck_id)
            return "", 204

        @self.app.get("/api/decks/<int:deck_id>/cards")
        def list_cards(deck_id):
            return jsonify(store.list_cards(deck_id))

        @self.app.put("/api/decks/<int:deck_id>/cards")
        def replace_cards(deck_id):
            return jsonify(store.replace_cards(deck_id, body()))

        @self.app.put("/api/decks/<int:deck_id>/cards/<scryfall_id>")
        def set_card(deck_id, scryfall_id):
            return jsonify(store.set_card(deck_id, scryfall_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>/cards/<scryfall_id>")
        def remove_card(deck_id, scryfall_id):
            store.remove_card(deck_id, scryfall_id, request.args.get("board"))
            return "", 204

        @self.app.get("/api/decks/<int:deck_id>/tags")
        def list_tags(deck_id):
            return jsonify(store.list_tags(deck_id))

        @self.app.post("/api/decks/<int:deck_id>/tags")
        def create_tag(deck_id):
            tag, created = store.create_tag(deck_id, body())
            return jsonify(tag), (201 if created else 200)

        @self.app.patch("/api/decks/<int:deck_id>/tags/<tag_id>")
        def rename_tag(deck_id, tag_id):
            return jsonify(store.rename_tag(deck_id, tag_id, body()))

        @self.app.delete("/api/decks/<int:deck_id>/tags/<tag_id>")
        def delete_tag(deck_id, tag_id):
            store.delete_tag(deck_id, tag_id)
            return "", 204

        @self.app.post("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags")
        def tag_card_by_name(deck_id, scryfall_id):
            return jsonify(store.tag_card(deck_id, scryfall_id, data=body()))

        @self.app.put("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags/<tag_id>")
        def tag_card(deck_id, scryfall_id, tag_id):
            return jsonify(store.tag_card(deck_id, scryfall_id, tag_id=tag_id))

        @self.app.delete("/api/decks/<int:deck_id>/cards/<scryfall_id>/tags/<tag_id>")
        def untag_card(deck_id, scryfall_id, tag_id):
            return jsonify(store.untag_card(deck_id, scryfall_id, tag_id))

        @self.app.post("/api/decks/<int:deck_id>/autotag")
        def autotag(deck_id):
            return jsonify(store.autotag(deck_id, body()))

    def run_dev(self):
        print("Starting Decksmith Backend in Dev Mode!")
        self.app.run(
            host="127.0.0.1",
            port=8080,
            debug=True
        )

    def run_prod(self):
        print("Starting Decksmith Backend in Production Mode!")
        serve(
            self.app,
            host="127.0.0.1",
            port=8080,
            threads=4
        )
        