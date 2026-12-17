"""Deck API tests.

Validation tests always run. The API tests need a Postgres database that already has the
schema from Rakiir/decksmith-db (including 04-cards-board-key-commander-quantity.sql);
point TEST_DATABASE_URL at it to run them. They empty the users, decks and cards tables.
"""

import os
import uuid

import pytest

from decksmith_backend.decks import ValidationError, parse_cards, parse_deck_update, parse_new_deck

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


# --- API (needs Postgres) ---------------------------------------------------

needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def client():
    from decksmith_backend.db import Database
    from decksmith_backend.decks import DeckStore
    from decksmith_backend.decksmith import Decksmith

    db = Database(TEST_DATABASE_URL)
    with db.connection() as conn:
        conn.execute("TRUNCATE users, decks, cards RESTART IDENTITY CASCADE")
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
    assert deck["cards"] == [{"scryfall_id": BOLT, "quantity": 4, "board": "main"}]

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

    assert client.put(f"{url}/{BOLT}", json={"quantity": 3}).json == {"scryfall_id": BOLT, "quantity": 3, "board": "main"}
    assert client.put(f"{url}/{BOLT}", json={"quantity": 1, "board": "sideboard"}).status_code == 200
    assert client.put(f"{url}/{BOLT}", json={"quantity": 4}).json["quantity"] == 4
    assert client.get(url).json == [
        {"scryfall_id": BOLT, "quantity": 4, "board": "main"},
        {"scryfall_id": BOLT, "quantity": 1, "board": "sideboard"},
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
    assert res.json["cards"] == [{"scryfall_id": BOLT, "quantity": 1, "board": "considering"}]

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
