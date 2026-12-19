"""Suggest deck tags from Scryfall's Tagger ("oracle") tags.

Only four roles are tagged automatically. Each maps to a Scryfall search on oracle tags:
https://scryfall.com/docs/syntax (otag:, oracletag:, function:).
"""

import json
import os
import time
import urllib.error
import urllib.request

SCRYFALL_API = os.environ.get("SCRYFALL_API_URL", "https://api.scryfall.com").rstrip("/")

# Deck tag name -> Scryfall search for cards with that role.
AUTO_TAGS = {
    "Ramp": "otag:ramp",
    "Card draw": "otag:draw",
    "Protection": "(otag:protects-permanent or otag:protects-creature)",
    "Removal": "otag:removal",
}

COLLECTION_CHUNK = 75  # Scryfall's /cards/collection limit
SEARCH_CHUNK = 20  # oracle ids per search, keeps the query short
REQUEST_GAP = 0.1  # Scryfall asks for 50-100 ms between requests
HEADERS = {"User-Agent": "Decksmith/1.0", "Accept": "application/json"}


class ScryfallError(Exception):
    pass


class ScryfallClient:
    """Minimal Scryfall API client (stdlib only) with polite request spacing."""

    def __init__(self, base_url=SCRYFALL_API, gap=REQUEST_GAP):
        self.base_url = base_url
        self.gap = gap
        self._last = 0.0

    def _request(self, url, body=None):
        wait = self._last + self.gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        data = json.dumps(body).encode() if body is not None else None
        headers = {**HEADERS, **({"Content-Type": "application/json"} if data else {})}
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            if e.code == 404:  # a search with no results
                return None
            raise ScryfallError(f"Scryfall returned {e.code}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise ScryfallError(f"could not reach Scryfall: {e}") from e
        finally:
            self._last = time.monotonic()

    def collection(self, scryfall_ids) -> list[dict]:
        cards = []
        for i in range(0, len(scryfall_ids), COLLECTION_CHUNK):
            chunk = scryfall_ids[i : i + COLLECTION_CHUNK]
            res = self._request(
                f"{self.base_url}/cards/collection", {"identifiers": [{"id": str(s)} for s in chunk]}
            )
            cards.extend((res or {}).get("data", []))
        return cards

    def search(self, query) -> list[dict]:
        from urllib.parse import urlencode

        url = f"{self.base_url}/cards/search?" + urlencode({"q": query, "unique": "cards"})
        cards = []
        while url:
            res = self._request(url)
            if not res:
                break
            cards.extend(res.get("data", []))
            url = res.get("next_page") if res.get("has_more") else None
        return cards


def oracle_id(card) -> str | None:
    """Oracle id of a card. Reversible cards keep it on their faces."""
    if card.get("oracle_id"):
        return card["oracle_id"]
    for face in card.get("card_faces") or []:
        if face.get("oracle_id"):
            return face["oracle_id"]
    return None


def suggest_tags(scryfall_ids, client: ScryfallClient | None = None) -> dict[str, list[str]]:
    """Return {tag name: [scryfall_id, ...]} for the given printings."""
    client = client or ScryfallClient()
    ids = [str(s) for s in dict.fromkeys(scryfall_ids)]
    if not ids:
        return {}

    by_oracle: dict[str, list[str]] = {}
    for card in client.collection(ids):
        oid = oracle_id(card)
        if oid and card.get("id") in ids:
            by_oracle.setdefault(oid, []).append(card["id"])
    oracle_ids = list(by_oracle)

    result: dict[str, list[str]] = {}
    for tag, query in AUTO_TAGS.items():
        matched = []
        for i in range(0, len(oracle_ids), SEARCH_CHUNK):
            chunk = oracle_ids[i : i + SEARCH_CHUNK]
            ids_clause = " or ".join(f"oracleid:{o}" for o in chunk)
            for card in client.search(f"{query} ({ids_clause})"):
                for sid in by_oracle.get(oracle_id(card) or "", []):
                    if sid not in matched:
                        matched.append(sid)
        if matched:
            result[tag] = matched
    return result
