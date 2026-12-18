import re
import scrython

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


def split_card_name_set(card) -> tuple[str, str] | tuple[None, None]:
    match = re.match(r"^(.*?)\s*\((.*?)\)$", str(card))
    if match:
        name = match.group(1)
        set = match.group(2)
        print(f"Card={card} :: Name={name}, Set={set}")
        return name, set
    else:
        return None, None


def get_card_by_name_fuzzy(input: str) -> tuple[str, str] | tuple[None, None]:
    try:
        card = scrython.cards.Named(fuzzy=input)
        name, set = split_card_name_set(card)
        return name, set
    except Exception as e:
        print(f"Exception Caught: {e}")
        return None, None
    

def get_card_by_name_exact(input: str) -> tuple[str, str] | tuple[None, None]:
    try:
        card = scrython.cards.Named(exact=input)
        name, set = split_card_name_set(card)
        return name, set
    except Exception as e:
        print(f"Exception Caught: {e}")
        return None, None
    

def get_card_by_set(set: str, number: str) -> tuple[str, str] | tuple[None, None]:
    try:
        card = scrython.cards.ByCodeNumber(code=set, number=number)
        name, set = split_card_name_set(card)
        return name, set
    except Exception as e:
        print(f"Exception: {e} set code {set}, number {number}")
        return None, None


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
