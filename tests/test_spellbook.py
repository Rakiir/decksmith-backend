from decksmith_backend.spellbook import DeckEntry, classify_cards, find_my_combos, parse_combo


def variant(id, cards, results, requires=()):
    return {
        "id": id,
        "uses": [{"card": {"id": i, "name": n}, "quantity": 1, "mustBeCommander": False} for i, n in enumerate(cards)],
        "requires": [{"template": {"id": 1, "name": t}, "quantity": 1} for t in requires],
        "produces": [{"feature": {"id": 1, "name": r}, "quantity": 1} for r in results],
        "bracketTag": "R",
    }


def test_parse_combo_counts_templates_as_cards():
    c = parse_combo(variant("1-2", ["Basalt Monolith"], ["Infinite colorless mana"], requires=["An untapper"]))
    assert c.card_count == 2 and c.is_two_card and c.is_infinite
    assert c.bracket_tag == "R"
    assert c.url == "https://commanderspellbook.com/combo/1-2/"


def test_find_my_combos_reads_included_and_follows_pages():
    pages = {
        "https://backend.commanderspellbook.com/find-my-combos": {
            "next": "https://backend.commanderspellbook.com/find-my-combos?offset=1",
            "results": {
                "identity": "UB",
                "included": [variant("a", ["Thassa's Oracle", "Demonic Consultation"], ["Win the game"])],
                "almostIncluded": [variant("b", ["X", "Y"], ["Infinite mana"])],
            },
        },
        "https://backend.commanderspellbook.com/find-my-combos?offset=1": {
            "next": None,
            "results": {"included": [variant("c", ["P", "Q", "R"], ["Infinite mana"])]},
        },
    }
    sent = []

    def post(url, payload):
        sent.append(payload)
        return pages[url]

    combos = find_my_combos([DeckEntry("Tasigur, the Golden Fang")], [DeckEntry("Thassa's Oracle")], post=post)
    assert [c.id for c in combos] == ["a", "c"]
    assert sent[0] == {
        "commanders": [{"card": "Tasigur, the Golden Fang", "quantity": 1}],
        "main": [{"card": "Thassa's Oracle", "quantity": 1}],
    }


def test_classify_cards_reads_flags():
    response = {
        "bracketTag": "R",
        "cards": [
            {"card": {"name": "Armageddon"}, "quantity": 1, "massLandDenial": True, "extraTurn": False},
            {"card": {"name": "Time Warp"}, "quantity": 1, "massLandDenial": False, "extraTurn": True},
            {"card": {"name": "Island"}, "quantity": 30, "massLandDenial": False, "extraTurn": False},
        ],
    }
    flags = classify_cards([], [DeckEntry("Armageddon")], post=lambda url, payload: response)
    assert flags.mass_land_denial == ["Armageddon"]
    assert flags.extra_turn == {"Time Warp": 1}
