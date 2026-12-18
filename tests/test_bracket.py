from decksmith_backend.bracket import BracketInputs, calculate_bracket, determine_bracket
from decksmith_backend.game_changers import (
    GAME_CHANGER_CATEGORIES,
    PERMANENT_FAST_MANA,
    GameChanger,
    GameChangerList,
    category_for,
)
from decksmith_backend.spellbook import CardFlags, Combo, DeckEntry, SpellbookError


def gc(name):
    return GameChanger(name=name, scryfall_id=None, oracle_id=None, category=category_for(name))


def combo(cards, results=("Infinite mana",), templates=()):
    return Combo(id="-".join(cards), cards=list(cards), templates=list(templates),
                 results=list(results), card_count=len(cards) + len(templates))


def test_category_table_has_all_59_game_changers():
    assert sum(len(cards) for cards in GAME_CHANGER_CATEGORIES.values()) == 59
    assert category_for("Mox Opal") == PERMANENT_FAST_MANA
    assert category_for("mana drain") == "Resource Advantage"
    assert category_for("Sol Ring") is None


def test_no_restricted_cards_is_bracket_2():
    assert determine_bracket(BracketInputs()) == (2, [])


def test_up_to_three_non_fast_mana_game_changers_is_bracket_3():
    inputs = BracketInputs(game_changers=[(gc("Rhystic Study"), 1), (gc("Demonic Tutor"), 1), (gc("Cyclonic Rift"), 1)])
    assert determine_bracket(inputs)[0] == 3


def test_any_fast_mana_game_changer_is_bracket_4():
    inputs = BracketInputs(game_changers=[(gc("Ancient Tomb"), 1)])
    assert determine_bracket(inputs)[0] == 4


def test_four_game_changers_is_bracket_4():
    names = ["Rhystic Study", "Demonic Tutor", "Cyclonic Rift", "Smothering Tithe"]
    assert determine_bracket(BracketInputs(game_changers=[(gc(n), 1) for n in names]))[0] == 4


def test_two_card_combo_is_bracket_4():
    inputs = BracketInputs(two_card_combos=[combo(["Dramatic Reversal", "Isochron Scepter"])])
    assert determine_bracket(inputs)[0] == 4


def test_two_extra_turn_cards_is_bracket_4_but_one_is_fine():
    assert determine_bracket(BracketInputs(extra_turn_cards={"Time Warp": 1}))[0] == 2
    assert determine_bracket(BracketInputs(extra_turn_cards={"Time Warp": 1, "Temporal Manipulation": 1}))[0] == 4


def test_seven_game_changers_is_bracket_5():
    names = ["Rhystic Study", "Demonic Tutor", "Cyclonic Rift", "Smothering Tithe",
             "Necropotence", "Force of Will", "Vampiric Tutor"]
    assert determine_bracket(BracketInputs(game_changers=[(gc(n), 1) for n in names]))[0] == 5


def test_four_fast_mana_is_bracket_5():
    names = ["Ancient Tomb", "Mox Opal", "Mox Amber", "Chrome Mox"]
    assert determine_bracket(BracketInputs(game_changers=[(gc(n), 1) for n in names]))[0] == 5


def test_mass_land_denial_is_bracket_5():
    assert determine_bracket(BracketInputs(mass_land_denial=["Armageddon"]))[0] == 5


def make_gc_list(names):
    return GameChangerList(fetcher=lambda: [gc(n) for n in names])


def test_calculate_bracket_end_to_end():
    gcs = make_gc_list(["Rhystic Study", "Mox Opal", "Thassa's Oracle", "Demonic Consultation"])
    combos = [
        combo(["Thassa's Oracle", "Demonic Consultation"], results=["Win the game"]),
        combo(["Card A", "Card B"], results=["Draw a card"]),  # not game-ending
        combo(["Card A", "Card B", "Card C"]),  # three cards
    ]
    report = calculate_bracket(
        commanders=[DeckEntry("Some Commander")],
        main=[DeckEntry("Rhystic Study"), DeckEntry("Thassa's Oracle"), DeckEntry("Demonic Consultation"), DeckEntry("Sol Ring")],
        gc_list=gcs,
        combo_finder=lambda c, m: combos,
        card_classifier=lambda c, m: CardFlags(),
    )
    assert report["bracket"] == 4
    assert report["game_changers"]["count"] == 3
    assert [c["cards"] for c in report["two_card_combos"]] == [["Thassa's Oracle", "Demonic Consultation"]]
    assert len(report["combos"]) == 3


def test_calculate_bracket_reports_failed_checks():
    def broken(c, m):
        raise SpellbookError("down")

    report = calculate_bracket(
        commanders=[DeckEntry("Some Commander")], main=[DeckEntry("Island", 30)],
        gc_list=make_gc_list([]), combo_finder=broken, card_classifier=broken,
    )
    assert report["bracket"] == 2
    assert report["checks"] == {"game_changers": True, "combos": False, "mass_land_denial_and_extra_turns": False}
    assert len(report["warnings"]) == 2


def test_double_faced_game_changer_matches_front_face():
    gcs = make_gc_list(["Front Face // Back Face"])
    assert gcs.lookup("Front Face") is not None
    assert gcs.lookup("front face // back face") is not None
    assert gcs.lookup("Other") is None


def test_game_changer_list_serves_stale_copy_when_refresh_fails():
    calls = {"n": 0}

    def fetcher():
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("scryfall down")
        return [gc("Rhystic Study")]

    gcs = GameChangerList(fetcher=fetcher, ttl_seconds=0)
    assert len(gcs.all()) == 1
    assert len(gcs.all()) == 1
    assert calls["n"] == 2
