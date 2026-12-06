from flask import Flask, jsonify, request
from waitress import serve

from .scryfall import autocomplete, get_card_by_name_exact, get_card_by_name_fuzzy, get_card_by_set

class Decksmith:

    def __init__(self):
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
        