"""Client for the Commander Spellbook REST API (https://backend.commanderspellbook.com/).

``POST /find-my-combos`` takes a decklist and returns every combo the deck can
assemble. ``POST /estimate-bracket`` classifies the deck's cards, which is
used here only for the mass land denial and extra turn flags that Scryfall
does not publish. The API answers in camelCase, so every read accepts both
camelCase and snake_case keys.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field

SPELLBOOK_API = "https://backend.commanderspellbook.com"
USER_AGENT = "Decksmith/1.0"
TIMEOUT_SECONDS = 30

# Words in a combo's results that make it game-ending rather than incidental
GAME_ENDING_MARKERS = ("infinite", "win the game", "lose the game")


class SpellbookError(Exception):
    pass


def _get(data: dict, snake: str, default=None):
    """Read a key that the API may send as camelCase or snake_case."""
    if snake in data:
        return data[snake]
    head, *rest = snake.split("_")
    camel = head + "".join(part.capitalize() for part in rest)
    return data.get(camel, default)


@dataclass
class DeckEntry:
    name: str
    quantity: int = 1


@dataclass
class Combo:
    id: str
    cards: list[str]
    templates: list[str]
    results: list[str]
    card_count: int
    bracket_tag: str | None = None
    description: str | None = None

    @property
    def is_two_card(self) -> bool:
        return self.card_count == 2

    @property
    def is_infinite(self) -> bool:
        return any(marker in result.lower() for result in self.results for marker in GAME_ENDING_MARKERS)

    @property
    def url(self) -> str:
        return f"https://commanderspellbook.com/combo/{self.id}/"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "cards": self.cards,
            "templates": self.templates,
            "results": self.results,
            "card_count": self.card_count,
            "two_card": self.is_two_card,
            "infinite": self.is_infinite,
            "bracket_tag": self.bracket_tag,
            "url": self.url,
        }


@dataclass
class CardFlags:
    mass_land_denial: list[str] = field(default_factory=list)
    extra_turn: dict[str, int] = field(default_factory=dict)


def _decklist_payload(commanders: list[DeckEntry], main: list[DeckEntry]) -> dict:
    return {
        "commanders": [{"card": c.name, "quantity": c.quantity} for c in commanders],
        "main": [{"card": c.name, "quantity": c.quantity} for c in main],
    }


def _post_json(url: str, payload: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    request.add_header("User-Agent", USER_AGENT)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise SpellbookError(f"Commander Spellbook returned HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise SpellbookError(f"Commander Spellbook request failed: {e}") from e


def parse_combo(variant: dict) -> Combo:
    uses = _get(variant, "uses", []) or []
    requires = _get(variant, "requires", []) or []
    produces = _get(variant, "produces", []) or []

    cards = [use["card"]["name"] for use in uses]
    templates = [req["template"]["name"] for req in requires]
    card_count = sum(_get(use, "quantity", 1) or 1 for use in uses) \
        + sum(_get(req, "quantity", 1) or 1 for req in requires)

    return Combo(
        id=str(variant["id"]),
        cards=cards,
        templates=templates,
        results=[p["feature"]["name"] for p in produces],
        card_count=card_count,
        bracket_tag=_get(variant, "bracket_tag"),
        description=_get(variant, "description"),
    )


def find_my_combos(commanders: list[DeckEntry], main: list[DeckEntry], post=_post_json) -> list[Combo]:
    """Every combo the deck already contains in full (with its own commanders)."""
    url = f"{SPELLBOOK_API}/find-my-combos"
    payload = _decklist_payload(commanders, main)
    combos: list[Combo] = []
    seen: set[str] = set()
    while url:
        page = post(url, payload)
        results = page.get("results", {}) or {}
        for variant in _get(results, "included", []) or []:
            combo = parse_combo(variant)
            if combo.id not in seen:
                seen.add(combo.id)
                combos.append(combo)
        url = page.get("next")
    return combos


def find_two_card_combos(commanders: list[DeckEntry], main: list[DeckEntry], post=_post_json) -> list[Combo]:
    """The deck's two-card combos that are infinite or end the game."""
    return [c for c in find_my_combos(commanders, main, post) if c.is_two_card and c.is_infinite]


def classify_cards(commanders: list[DeckEntry], main: list[DeckEntry], post=_post_json) -> CardFlags:
    """Mass land denial and extra turn cards in the deck, as Commander Spellbook classifies them."""
    data = post(f"{SPELLBOOK_API}/estimate-bracket", _decklist_payload(commanders, main))
    flags = CardFlags()
    for entry in _get(data, "cards", []) or []:
        name = entry["card"]["name"]
        quantity = _get(entry, "quantity", 1) or 1
        if _get(entry, "mass_land_denial", False):
            flags.mass_land_denial.append(name)
        if _get(entry, "extra_turn", False):
            flags.extra_turn[name] = flags.extra_turn.get(name, 0) + quantity
    return flags
