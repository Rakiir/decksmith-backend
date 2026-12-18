from flask import Flask, jsonify, request
from waitress import serve

from .bracket import calculate_bracket
from .game_changers import game_changers
from .scryfall import autocomplete, get_card_by_name_exact, get_card_by_name_fuzzy, get_card_by_set, get_card_names_by_ids
from .spellbook import DeckEntry, SpellbookError, find_my_combos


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

        @self.app.route("/api/gamechangers")
        def list_game_changers():
            refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
            try:
                cards = game_changers.all(force_refresh=refresh)
            except Exception as e:
                print(f"Game Changer fetch error: {e}")
                return jsonify({"error": "Could not fetch Game Changers from Scryfall"}), 502
            return jsonify({"count": len(cards), "cards": [gc.to_dict() for gc in cards]})

        @self.app.route("/api/deck/combos", methods=["POST"])
        def deck_combos():
            try:
                commanders, main = parse_deck_request(request.get_json(silent=True))
                combos = find_my_combos(commanders, main)
            except DeckRequestError as e:
                return jsonify({"error": str(e)}), 400
            except SpellbookError as e:
                print(f"Commander Spellbook error: {e}")
                return jsonify({"error": "Could not reach Commander Spellbook"}), 502
            except Exception as e:
                print(f"Combo lookup error: {e}")
                return jsonify({"error": "Could not look up the deck's combos"}), 502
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
                return jsonify({"error": str(e)}), 400
            except Exception as e:
                print(f"Bracket calculation error: {e}")
                return jsonify({"error": "Could not calculate the deck's bracket"}), 502
            return jsonify(report)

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
        