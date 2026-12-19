"""Deck API tests.

Validation tests always run. The API tests need a Postgres database that already has the
schema from Rakiir/decksmith-db (including 04-cards-board-key-commander-quantity.sql and 06-deck-tags.sql);
point TEST_DATABASE_URL at it to run them. They empty the users, decks, cards and tag tables.
"""

import os
import uuid

import pytest

from decksmith_backend.decks import ValidationError, parse_cards, parse_deck_update, parse_new_deck, parse_tag_name

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
BOLT = "e3285e6b-3e79-4d7c-bf96-d920f973b80d"
SOL_RING = "4cbc6901-6a4a-4d0a-83ea-7eefa3b35021"
COMMANDER = "ad1b5b0b-7f5c-4c0e-8a9b-cf4b9c1d8a77"


# --- validation (no database) ---------------------------------------------


def test_parse_cards_merges_repeats_and_defaults():
    cards = parse_cards([
        {"scryfall_id": BOLT},
        {"scryfall_id": BOLT, "quantity": 2},
        {"scryfall_id": BOLT, "board": "sideboard"},
    ])
    assert cards == [
        {"scryfall_id": uuid.UUID(BOLT), "quantity": 3, "board": "main"},
        {"scryfall_id": uuid.UUID(BOLT), "quantity": 1, "board": "sideboard"},
    ]


@pytest.mark.parametrize("card", [
    {"scryfall_id": "not-a-uuid"},
    {"scryfall_id": BOLT, "quantity": 0},
    {"scryfall_id": BOLT, "quantity": -1},
    {"scryfall_id": BOLT, "quantity": True},
    {"scryfall_id": BOLT, "quantity": "2"},
    {"scryfall_id": BOLT, "board": "maybeboard"},
])
def test_parse_cards_rejects_bad_cards(card):
    with pytest.raises(ValidationError):
        parse_cards([card])


def test_parse_new_deck_requires_title_and_format():
    with pytest.raises(ValidationError):
        parse_new_deck({"format": "pauper"})
    with pytest.raises(ValidationError):
        parse_new_deck({"title": "x", "format": "modern"})
    with pytest.raises(ValidationError):
        parse_new_deck(None)


def test_commander_board_only_in_commander_decks():
    with pytest.raises(ValidationError):
        parse_new_deck({"title": "x", "format": "pauper", "cards": [{"scryfall_id": BOLT, "board": "commander"}]})
    parse_new_deck({"title": "x", "format": "commander", "cards": [{"scryfall_id": BOLT, "board": "commander"}]})


def test_parse_deck_update_rejects_unknown_and_empty_title():
    with pytest.raises(ValidationError):
        parse_deck_update({"owner": 3})
    with pytest.raises(ValidationError):
        parse_deck_update({"title": " "})
    assert parse_deck_update({"description": None}) == {"description": None}


def test_parse_tag_name_trims_and_rejects_bad_names():
    assert parse_tag_name({"name": "  Card   draw "}) == "Card draw"
    for bad in [{"name": "  "}, {"name": 3}, {}, None, {"name": "x" * 51}]:
        with pytest.raises(ValidationError):
            parse_tag_name(bad)


# --- API (needs Postgres) ---------------------------------------------------

needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def client():
    from decksmith_backend.db import Database
    from decksmith_backend.decks import DeckStore
    from decksmith_backend.decksmith import Decksmith

    db = Database(TEST_DATABASE_URL)
    with db.connection() as conn:
        conn.execute("TRUNCATE users, decks, cards, deck_tags, card_tags RESTART IDENTITY CASCADE")
    app = Decksmith(DeckStore(db)).app
    app.testing = True
    client = app.test_client()
    res = client.post("/api/auth/register", json={"email": "alice@example.com", "password": "correct horse"})
    assert res.status_code == 201, res.json
    yield client
    db.close()


def new_deck(client, **overrides):
    payload = {"title": "Burn", "format": "pauper", **overrides}
    res = client.post("/api/decks", json=payload)
    assert res.status_code == 201, res.json
    return res.json


@needs_db
def test_deck_crud(client):
    assert client.get("/api/decks").json == []

    deck = new_deck(client, description="Go face", cards=[{"scryfall_id": BOLT, "quantity": 4}])
    assert deck["title"] == "Burn"
    assert deck["cards"] == [{"scryfall_id": BOLT, "quantity": 4, "board": "main", "tags": []}]

    listed = client.get("/api/decks").json
    assert [(d["id"], d["card_count"]) for d in listed] == [(deck["id"], 4)]

    res = client.patch(f"/api/decks/{deck['id']}", json={"title": "Red Deck Wins", "primer": "Attack."})
    assert res.status_code == 200
    assert res.json["title"] == "Red Deck Wins"
    assert res.json["primer"] == "Attack."
    assert res.json["description"] == "Go face"
    assert res.json["updated_at"] >= deck["updated_at"]

    assert client.delete(f"/api/decks/{deck['id']}").status_code == 204
    assert client.get(f"/api/decks/{deck['id']}").status_code == 404
    assert client.delete(f"/api/decks/{deck['id']}").status_code == 404


@needs_db
def test_card_in_main_and_sideboard(client):
    deck = new_deck(client)
    url = f"/api/decks/{deck['id']}/cards"

    assert client.put(f"{url}/{BOLT}", json={"quantity": 3}).json == {"scryfall_id": BOLT, "quantity": 3, "board": "main", "tags": []}
    assert client.put(f"{url}/{BOLT}", json={"quantity": 1, "board": "sideboard"}).status_code == 200
    assert client.put(f"{url}/{BOLT}", json={"quantity": 4}).json["quantity"] == 4
    assert client.get(url).json == [
        {"scryfall_id": BOLT, "quantity": 4, "board": "main", "tags": []},
        {"scryfall_id": BOLT, "quantity": 1, "board": "sideboard", "tags": []},
    ]

    assert client.delete(f"{url}/{BOLT}?board=sideboard").status_code == 204
    assert [c["board"] for c in client.get(url).json] == ["main"]
    assert client.delete(f"{url}/{BOLT}?board=sideboard").status_code == 404
    assert client.delete(f"{url}/{BOLT}").status_code == 204
    assert client.get(url).json == []


@needs_db
def test_replace_cards_and_commander(client):
    deck = new_deck(client, title="EDH", format="commander")
    url = f"/api/decks/{deck['id']}/cards"

    res = client.put(url, json={"cards": [
        {"scryfall_id": SOL_RING},
        {"scryfall_id": COMMANDER, "board": "commander"},
    ]})
    assert res.status_code == 200
    assert [c["board"] for c in res.json["cards"]] == ["commander", "main"]

    res = client.put(url, json=[{"scryfall_id": BOLT, "board": "considering"}])
    assert res.json["cards"] == [{"scryfall_id": BOLT, "quantity": 1, "board": "considering", "tags": []}]

    client.put(f"{url}/{COMMANDER}", json={"board": "commander"})
    assert client.patch(f"/api/decks/{deck['id']}", json={"format": "pauper"}).status_code == 400
    client.delete(f"{url}/{COMMANDER}")
    assert client.patch(f"/api/decks/{deck['id']}", json={"format": "pauper"}).json["format"] == "pauper"
    assert client.put(f"{url}/{COMMANDER}", json={"board": "commander"}).status_code == 400


@needs_db
def test_bad_requests(client):
    deck = new_deck(client)
    assert client.post("/api/decks", json={"title": "x"}).status_code == 400
    assert client.post("/api/decks", data="nope").status_code == 400
    assert client.put(f"/api/decks/{deck['id']}/cards/not-a-uuid", json={}).status_code == 400
    assert client.put(f"/api/decks/{deck['id']}/cards/{BOLT}", json={"quantity": 0}).status_code == 400
    assert client.put(f"/api/decks/{deck['id']}/cards", json={"cards": "x"}).status_code == 400
    assert client.get("/api/decks/999/cards").status_code == 404


@needs_db
def test_tags_per_deck(client):
    deck = new_deck(client, cards=[{"scryfall_id": BOLT, "quantity": 4}, {"scryfall_id": SOL_RING}])
    other = new_deck(client, title="Other", cards=[{"scryfall_id": BOLT}])
    tags_url = f"/api/decks/{deck['id']}/tags"
    card_url = f"/api/decks/{deck['id']}/cards"

    res = client.post(tags_url, json={"name": "Removal"})
    assert res.status_code == 201
    removal = res.json
    assert removal == {"id": removal["id"], "name": "Removal", "card_count": 0}
    # Same name, any case: the existing tag comes back.
    res = client.post(tags_url, json={"name": "removal"})
    assert (res.status_code, res.json["id"]) == (200, removal["id"])

    # Existing tag by id, new tag by name.
    res = client.put(f"{card_url}/{BOLT}/tags/{removal['id']}")
    assert res.status_code == 200
    res = client.post(f"{card_url}/{BOLT}/tags", json={"name": "Burn"})
    assert res.status_code == 200
    bolt = next(c for c in res.json["cards"] if c["scryfall_id"] == BOLT)
    assert bolt["tags"] == ["Burn", "Removal"]
    assert [(t["name"], t["card_count"]) for t in res.json["tags"]] == [("Burn", 1), ("Removal", 1)]

    # Tags do not leak into another deck, and another deck's tags cannot be used here.
    assert client.get(f"/api/decks/{other['id']}").json["tags"] == []
    assert client.get(f"/api/decks/{other['id']}").json["cards"][0]["tags"] == []
    assert client.put(f"/api/decks/{other['id']}/cards/{BOLT}/tags/{removal['id']}").status_code == 404

    # A tag follows the card into another board.
    client.put(f"{card_url}/{BOLT}", json={"quantity": 1, "board": "sideboard"})
    side = [c for c in client.get(card_url).json if c["board"] == "sideboard"][0]
    assert side["tags"] == ["Burn", "Removal"]

    # Rename, with a clash check.
    burn_id = next(t["id"] for t in client.get(tags_url).json if t["name"] == "Burn")
    assert client.patch(f"{tags_url}/{burn_id}", json={"name": "REMOVAL"}).status_code == 400
    assert client.patch(f"{tags_url}/{burn_id}", json={"name": "Face damage"}).json["name"] == "Face damage"

    # Untag, then untagging again is a 404.
    res = client.delete(f"{card_url}/{BOLT}/tags/{removal['id']}")
    assert next(c for c in res.json["cards"] if c["scryfall_id"] == BOLT)["tags"] == ["Face damage"]
    assert client.delete(f"{card_url}/{BOLT}/tags/{removal['id']}").status_code == 404

    # Cards that leave the deck lose their tags; the tag stays in the deck's list.
    client.post(f"{card_url}/{SOL_RING}/tags", json={"name": "Ramp"})
    res = client.put(card_url, json={"cards": [{"scryfall_id": BOLT, "quantity": 4}]})
    assert [(t["name"], t["card_count"]) for t in res.json["tags"]] == [("Face damage", 1), ("Ramp", 0), ("Removal", 0)]

    # Can't tag a card that isn't in the deck.
    assert client.post(f"{card_url}/{SOL_RING}/tags", json={"name": "Ramp"}).status_code == 404

    # Deleting a tag removes it from cards.
    assert client.delete(f"{tags_url}/{burn_id}").status_code == 204
    assert client.get(card_url).json[0]["tags"] == []
    assert client.delete(f"{tags_url}/{burn_id}").status_code == 404
    assert client.post(tags_url, json={"name": " "}).status_code == 400


@needs_db
def test_decks_need_login_and_are_per_user(client):
    deck = new_deck(client)
    commander = new_deck(client, title="EDH", format="commander")
    assert [d["id"] for d in client.get("/api/decks?format=pauper").json] == [deck["id"]]
    assert [d["id"] for d in client.get("/api/decks?format=commander").json] == [commander["id"]]
    assert client.get("/api/decks?format=modern").status_code == 400

    client.post("/api/auth/logout")
    assert client.get("/api/decks").status_code == 401
    assert client.post("/api/decks", json={"title": "x", "format": "pauper"}).status_code == 401

    client.post("/api/auth/register", json={"email": "bob@example.com", "password": "hunter2hunter2"})
    assert client.get("/api/decks").json == []
    assert client.get(f"/api/decks/{deck['id']}").status_code == 404
    assert client.delete(f"/api/decks/{deck['id']}").status_code == 404


@needs_db
def test_tags_need_login_and_owner(client):
    deck = new_deck(client, cards=[{"scryfall_id": BOLT}])
    tags_url = f"/api/decks/{deck['id']}/tags"
    assert client.post(tags_url, json={"name": "Removal"}).status_code == 201

    client.post("/api/auth/logout")
    assert client.get(tags_url).status_code == 401
    assert client.post(f"/api/decks/{deck['id']}/autotag").status_code == 401

    client.post("/api/auth/register", json={"email": "bob@example.com", "password": "hunter2hunter2"})
    assert client.get(tags_url).status_code == 404
    assert client.post(f"/api/decks/{deck['id']}/cards/{BOLT}/tags", json={"name": "Mine"}).status_code == 404
