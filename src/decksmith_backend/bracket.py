"""Commander bracket calculation, per the December 14, 2026 bracket update.

    1 Exhibition   no Game Changers, no two-card combos, no mass land denial,
                   no multiple extra turns. Theme first.
    2 Battlecruiser same card limits as Exhibition.
    3 Clash        up to 3 Game Changers, none of them Permanent Fast Mana.
                   No two-card combos, no mass land denial, no multiple extra turns.
    4 High-Power   up to 6 Game Changers, at most 3 of them Permanent Fast Mana.
                   Two-card combos and extra turns allowed. No mass land denial.
    5 Unlimited    no restrictions.

Brackets 1 and 2 share the same card limits and differ only in intent, so a
deck that fits them is reported as bracket 2, the lowest bracket the cards
alone can place it in, with bracket 1 noted as available.

Source: https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026
"""

from dataclasses import dataclass, field

from .game_changers import GameChanger, GameChangerList, game_changers as default_game_changers
from .spellbook import (
    CardFlags,
    Combo,
    DeckEntry,
    SpellbookError,
    classify_cards,
    find_my_combos,
)

BRACKET_NAMES = {
    1: "Exhibition",
    2: "Battlecruiser",
    3: "Clash",
    4: "High-Power",
    5: "Unlimited",
}

CLASH_MAX_GAME_CHANGERS = 3
HIGH_POWER_MAX_GAME_CHANGERS = 6
HIGH_POWER_MAX_FAST_MANA = 3
MAX_EXTRA_TURN_CARDS = 1  # "Do you intend to take more than one additional turn?"


@dataclass
class BracketInputs:
    game_changers: list[tuple[GameChanger, int]] = field(default_factory=list)
    two_card_combos: list[Combo] = field(default_factory=list)
    mass_land_denial: list[str] = field(default_factory=list)
    extra_turn_cards: dict[str, int] = field(default_factory=dict)

    @property
    def game_changer_count(self) -> int:
        return sum(quantity for _, quantity in self.game_changers)

    @property
    def fast_mana_count(self) -> int:
        return sum(quantity for gc, quantity in self.game_changers if gc.is_fast_mana)

    @property
    def extra_turn_count(self) -> int:
        return sum(self.extra_turn_cards.values())


def determine_bracket(inputs: BracketInputs) -> tuple[int, list[str]]:
    """The lowest bracket the deck fits, and the reasons it can't go lower."""
    gc = inputs.game_changer_count
    fast = inputs.fast_mana_count
    combos = len(inputs.two_card_combos)
    extra_turns = inputs.extra_turn_count

    reasons_5: list[str] = []
    if inputs.mass_land_denial:
        reasons_5.append(f"Mass land denial: {', '.join(inputs.mass_land_denial)}")
    if gc > HIGH_POWER_MAX_GAME_CHANGERS:
        reasons_5.append(f"{gc} Game Changers (High-Power allows up to {HIGH_POWER_MAX_GAME_CHANGERS})")
    if fast > HIGH_POWER_MAX_FAST_MANA:
        reasons_5.append(f"{fast} fast mana Game Changers (High-Power allows up to {HIGH_POWER_MAX_FAST_MANA})")
    if reasons_5:
        return 5, reasons_5

    reasons_4: list[str] = []
    if gc > CLASH_MAX_GAME_CHANGERS:
        reasons_4.append(f"{gc} Game Changers (Clash allows up to {CLASH_MAX_GAME_CHANGERS})")
    if fast > 0:
        reasons_4.append(f"{fast} fast mana Game Changer(s) (not allowed below High-Power)")
    if combos:
        reasons_4.append(f"{combos} two-card combo(s) (not allowed below High-Power)")
    if extra_turns > MAX_EXTRA_TURN_CARDS:
        reasons_4.append(f"{extra_turns} extra turn cards (more than one extra turn is not allowed below High-Power)")
    if reasons_4:
        return 4, reasons_4

    if gc > 0:
        return 3, [f"{gc} Game Changer(s) (Exhibition and Battlecruiser allow none)"]

    return 2, []


def resolve_game_changers(cards: list[DeckEntry], gc_list: GameChangerList) -> list[tuple[GameChanger, int]]:
    found: dict[str, tuple[GameChanger, int]] = {}
    for card in cards:
        gc = gc_list.lookup(card.name)
        if gc is None:
            continue
        _, quantity = found.get(gc.name, (gc, 0))
        found[gc.name] = (gc, quantity + card.quantity)
    return list(found.values())


def calculate_bracket(
    commanders: list[DeckEntry],
    main: list[DeckEntry],
    gc_list: GameChangerList = default_game_changers,
    combo_finder=find_my_combos,
    card_classifier=classify_cards,
) -> dict:
    """Bracket report for a Commander deck."""
    all_cards = commanders + main
    inputs = BracketInputs(game_changers=resolve_game_changers(all_cards, gc_list))
    warnings: list[str] = []

    all_combos: list[Combo] = []
    combos_checked = True
    try:
        all_combos = combo_finder(commanders, main)
    except (SpellbookError, KeyError, TypeError, ValueError) as e:
        combos_checked = False
        warnings.append(f"Two-card combos were not checked: {e}")
    inputs.two_card_combos = [c for c in all_combos if c.is_two_card and c.is_infinite]

    flags_checked = True
    try:
        flags: CardFlags = card_classifier(commanders, main)
        inputs.mass_land_denial = flags.mass_land_denial
        inputs.extra_turn_cards = flags.extra_turn
    except (SpellbookError, KeyError, TypeError, ValueError) as e:
        flags_checked = False
        warnings.append(f"Mass land denial and extra turns were not checked: {e}")

    bracket, reasons = determine_bracket(inputs)
    notes = []
    if bracket == 2:
        notes.append("This deck's cards also fit Bracket 1 (Exhibition) if it is built theme-first.")
    if not (combos_checked and flags_checked):
        notes.append("Some checks could not run, so the real bracket may be higher.")

    return {
        "bracket": bracket,
        "bracket_name": BRACKET_NAMES[bracket],
        "reasons": reasons,
        "notes": notes,
        "warnings": warnings,
        "game_changers": {
            "count": inputs.game_changer_count,
            "fast_mana_count": inputs.fast_mana_count,
            "cards": [{**gc.to_dict(), "quantity": q} for gc, q in inputs.game_changers],
        },
        "two_card_combos": [c.to_dict() for c in inputs.two_card_combos],
        "combos": [c.to_dict() for c in all_combos],
        "mass_land_denial": inputs.mass_land_denial,
        "extra_turn_cards": inputs.extra_turn_cards,
        "checks": {
            "game_changers": True,
            "combos": combos_checked,
            "mass_land_denial_and_extra_turns": flags_checked,
        },
    }

