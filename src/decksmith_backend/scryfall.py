from typing import Any

import scrython
from scrython.base import ScryfallError

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.completion import ThreadedCompleter


def get_mana_symbols():
    # Get all symbols
    symbols = scrython.symbology.All()

    # Filter to mana symbols only
    mana_symbols = [s for s in symbols.data if s.represents_mana]
    return mana_symbols


def get_hybrid_symbols():
    # Get all symbols
    symbols = scrython.symbology.All()

    # Find hybrid symbols
    hybrid_symbols = [s for s in symbols.data if s.hybrid]
    return hybrid_symbols


class CardNotFound(Exception):
    """Raised when Scryfall has no card matching a lookup."""


class ScryfallUnavailable(Exception):
    """Raised when Scryfall could not be reached or returned an unexpected error."""


class InvalidSearch(Exception):
    """Raised when Scryfall rejects a search query (bad syntax, etc.)."""


SEARCH_PARAMS = ("unique", "order", "dir", "include_extras", "include_multilingual", "include_variations")

FACE_FIELDS = ("name", "mana_cost", "type_line", "oracle_text", "flavor_text", "colors",
               "power", "toughness", "loyalty", "defense", "artist", "image_uris")


def serialize_card(data: dict[str, Any]) -> dict[str, Any]:
    """Turn a raw Scryfall card object into the JSON shape the frontend uses."""
    faces = data.get("card_faces") or []
    image_uris = data.get("image_uris")
    if not image_uris and faces:
        # Double-faced cards keep their images on each face; use the front as the card image.
        image_uris = faces[0].get("image_uris")

    return {
        "scryfall_id": data.get("id"),
        "oracle_id": data.get("oracle_id"),
        "name": data.get("name"),
        "set": data.get("set"),
        "set_name": data.get("set_name"),
        "collector_number": data.get("collector_number"),
        "rarity": data.get("rarity"),
        "layout": data.get("layout"),
        "mana_cost": data.get("mana_cost"),
        "cmc": data.get("cmc"),
        "type_line": data.get("type_line"),
        "oracle_text": data.get("oracle_text"),
        "colors": data.get("colors"),
        "color_identity": data.get("color_identity", []),
        "keywords": data.get("keywords", []),
        "power": data.get("power"),
        "toughness": data.get("toughness"),
        "loyalty": data.get("loyalty"),
        "defense": data.get("defense"),
        "legalities": data.get("legalities", {}),
        "prices": data.get("prices", {}),
        "image_uris": image_uris or {},
        "card_faces": [{k: f.get(k) for k in FACE_FIELDS if k in f} for f in faces],
        "scryfall_uri": data.get("scryfall_uri"),
    }


def _lookup(handler, **kwargs) -> dict[str, Any]:
    try:
        card = handler(**kwargs)
    except ScryfallError as e:
        if e.status == 404:
            raise CardNotFound(e.details) from e
        raise ScryfallUnavailable(e.details) from e
    except Exception as e:
        print(f"Scryfall request failed ({kwargs}): {e}")
        raise ScryfallUnavailable(str(e)) from e
    return serialize_card(card.to_dict())


def get_card_by_name_fuzzy(input: str) -> dict[str, Any]:
    return _lookup(scrython.cards.Named, fuzzy=input)


def get_card_by_name_exact(input: str) -> dict[str, Any]:
    return _lookup(scrython.cards.Named, exact=input)


def get_card_by_set(set: str, number: str) -> dict[str, Any]:
    return _lookup(scrython.cards.ByCodeNumber, code=set, number=number)


def search_cards(query: str, page: int = 1, **options: str) -> dict[str, Any]:
    """Run a full Scryfall search (https://scryfall.com/docs/syntax), one page of up to 175 cards."""
    params = {k: v for k, v in options.items() if k in SEARCH_PARAMS and v}
    try:
        results = scrython.cards.Search(q=query, page=page, **params)
    except ScryfallError as e:
        if e.status == 404:
            # Scryfall answers 404 when a valid query matches nothing.
            return {"total_cards": 0, "has_more": False, "page": page, "data": [], "warnings": e.warnings or []}
        if e.status == 400:
            raise InvalidSearch(e.details) from e
        raise ScryfallUnavailable(e.details) from e
    except Exception as e:
        print(f"Scryfall search failed (q={query!r}): {e}")
        raise ScryfallUnavailable(str(e)) from e

    raw = results.to_dict()
    return {
        "total_cards": raw.get("total_cards", 0),
        "has_more": raw.get("has_more", False),
        "page": page,
        "data": [serialize_card(c) for c in raw.get("data", [])],
        "warnings": raw.get("warnings") or [],
    }


def autocomplete(input: str) -> list[str]:
    if not input or len(input.strip()) < 2:
        return []

    try:
        suggestions = scrython.cards.Autocomplete(q=input)
        return suggestions.data
    except Exception as e:
        print(f"Autocomplete error: {e}")
        return []


class CardCompleter(Completer):

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor

        if len(text.strip()) < 2:
            return

        try:
            suggestions = autocomplete(text)

            for suggestion in suggestions:
                yield Completion(
                    suggestion,
                    start_position=-len(text)
                )

        except Exception:
            return


def card_autocompleter():
    session = PromptSession(
        completer=ThreadedCompleter(CardCompleter()),
        complete_while_typing=True
    )

    while True:
        try:
            card = session.prompt("Search for a card: ")
            print(f"Selected: {card}")

        except (KeyboardInterrupt, EOFError):
            break

def get_card_names_by_ids(scryfall_ids: list[str]) -> dict[str, str]:
    """Map Scryfall card ids to card names, 75 ids per request (Scryfall's limit)."""
    names: dict[str, str] = {}
    unique_ids = list(dict.fromkeys(scryfall_ids))
    for start in range(0, len(unique_ids), 75):
        chunk = unique_ids[start:start + 75]
        result = scrython.cards.Collection(data={"identifiers": [{"id": i} for i in chunk]})
        for card in result.data:
            data = card if isinstance(card, dict) else card.to_dict()
            names[data["id"]] = data["name"]
    return names
