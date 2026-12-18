import pytest

from decksmith_backend import decksmith as decksmith_module
from decksmith_backend.decksmith import Decksmith, DeckRequestError, parse_deck_request


@pytest.fixture
def client():
    return Decksmith().app.test_client()


def test_parse_deck_request_accepts_names_objects_and_ids(monkeypatch):
    monkeypatch.setattr(decksmith_module, "get_card_names_by_ids", lambda ids: {"abc": "Sol Ring"})
    commanders, main = parse_deck_request({
        "commanders": ["Atraxa, Praetors' Voice"],
        "cards": [{"name": "Island", "quantity": 10}, {"scryfall_id": "abc"}],
    })
    assert [(c.name, c.quantity) for c in commanders] == [("Atraxa, Praetors' Voice", 1)]
    assert [(c.name, c.quantity) for c in main] == [("Island", 10), ("Sol Ring", 1)]


@pytest.mark.parametrize("body", [None, [], {}, {"cards": "Island"}, {"cards": [{"quantity": 0, "name": "x"}]}, {"cards": [{}]}])
def test_parse_deck_request_rejects_bad_input(body):
    with pytest.raises(DeckRequestError):
        parse_deck_request(body)


def test_bracket_route_rejects_bad_body(client):
    response = client.post("/api/deck/bracket", json={"cards": "nope"})
    assert response.status_code == 400


def test_bracket_route_returns_report(client, monkeypatch):
    monkeypatch.setattr(decksmith_module, "calculate_bracket", lambda c, m: {"bracket": 3, "bracket_name": "Clash"})
    response = client.post("/api/deck/bracket", json={"commanders": ["X"], "cards": ["Y"]})
    assert response.status_code == 200
    assert response.get_json()["bracket"] == 3
