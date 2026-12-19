"""Auto-tag tests. Scryfall is faked; the API test needs TEST_DATABASE_URL (see test_decks.py)."""

import re

import pytest

from decksmith_backend import autotag
from decksmith_backend.autotag import AUTO_TAGS, ScryfallClient, oracle_id, suggest_tags

from .test_decks import BOLT, SOL_RING, client, needs_db, new_deck  # noqa: F401

RING_ORACLE = "6ad8011d-3471-4369-9d68-b264cc027487"
BOLT_ORACLE = "4457ed35-7c10-48c8-9776-456485fdf070"
OTHER_PRINT = "bd3d4d9c-0fd2-4b1a-9f10-0d58ab1b1a9c"  # a second Sol Ring printing

CARDS = {
    SOL_RING: {"id": SOL_RING, "oracle_id": RING_ORACLE},
    OTHER_PRINT: {"id": OTHER_PRINT, "oracle_id": RING_ORACLE},
    BOLT: {"id": BOLT, "card_faces": [{"oracle_id": BOLT_ORACLE}]},
}
ROLES = {RING_ORACLE: {"otag:ramp"}, BOLT_ORACLE: {"otag:removal"}}


class FakeScryfall(ScryfallClient):
    def __init__(self):
        super().__init__(gap=0)
        self.queries = []

    def collection(self, ids):
        return [CARDS[i] for i in ids if i in CARDS]

    def search(self, query):
        self.queries.append(query)
        wanted = set(re.findall(r"oracleid:([0-9a-f-]+)", query))
        hits = []
        for oid in wanted:
            if any(tag in query for tag in ROLES.get(oid, ())):
                hits.append({"id": "whatever", "oracle_id": oid})
        return hits


def test_oracle_id_reads_faces():
    assert oracle_id({"oracle_id": "a"}) == "a"
    assert oracle_id({"card_faces": [{"oracle_id": "b"}]}) == "b"
    assert oracle_id({}) is None


def test_suggest_tags_maps_roles_to_printings():
    fake = FakeScryfall()
    assert suggest_tags([SOL_RING, OTHER_PRINT, BOLT, SOL_RING], fake) == {
        "Ramp": [SOL_RING, OTHER_PRINT],
        "Removal": [BOLT],
    }
    # One search per tag for a small deck, each limited to the deck's cards.
    assert len(fake.queries) == len(AUTO_TAGS)
    assert all(f"oracleid:{RING_ORACLE}" in q for q in fake.queries)
    assert suggest_tags([], fake) == {}


def test_suggest_tags_chunks_long_decks(monkeypatch):
    monkeypatch.setattr(autotag, "SEARCH_CHUNK", 1)
    fake = FakeScryfall()
    suggest_tags([SOL_RING, BOLT], fake)
    assert len(fake.queries) == 2 * len(AUTO_TAGS)


@needs_db
def test_autotag_endpoint(client, monkeypatch):
    monkeypatch.setattr(autotag, "suggest_tags", lambda ids: suggest_tags(ids, FakeScryfall()))
    deck = new_deck(client, cards=[{"scryfall_id": BOLT}, {"scryfall_id": SOL_RING}])
    url = f"/api/decks/{deck['id']}/autotag"

    # Only the cards asked for.
    res = client.post(url, json={"scryfall_ids": [SOL_RING]})
    assert res.status_code == 200
    assert res.json["added"] == {"Ramp": 1}
    assert [t["name"] for t in res.json["deck"]["tags"]] == ["Ramp"]

    # Whole deck; already-tagged cards are not counted again, and a hand-made tag of the
    # same name (any case) is reused.
    client.post(f"/api/decks/{deck['id']}/tags", json={"name": "removal"})
    res = client.post(url)
    assert res.json["added"] == {"Ramp": 0, "removal": 1}
    tags = {c["scryfall_id"]: c["tags"] for c in res.json["deck"]["cards"]}
    assert tags == {BOLT: ["removal"], SOL_RING: ["Ramp"]}

    assert client.post(url, json={"scryfall_ids": "x"}).status_code == 400
    assert client.post("/api/decks/999/autotag").status_code == 404


@needs_db
def test_autotag_reports_scryfall_failure(client, monkeypatch):
    def boom(ids):
        raise autotag.ScryfallError("could not reach Scryfall")

    monkeypatch.setattr(autotag, "suggest_tags", boom)
    deck = new_deck(client, cards=[{"scryfall_id": BOLT}])
    res = client.post(f"/api/decks/{deck['id']}/autotag")
    assert res.status_code == 502
    assert res.json["error"] == "scryfall_unavailable"
    assert "Scryfall" in res.json["details"]
