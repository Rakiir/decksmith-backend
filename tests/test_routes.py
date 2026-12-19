"""Route tests with Scryfall's HTTP layer stubbed out, so they run offline."""
import pytest
from scrython.base import ScryfallError, ScrythonRequestHandler

from decksmith_backend import decksmith as decksmith_module
from decksmith_backend.decksmith import Decksmith, DeckRequestError, parse_deck_request

BOLT = {
    "object": "card", "id": "e3285e6b-3e79-4d7c-bf96-d920f973b80c", "oracle_id": "4457ed35",
    "name": "Lightning Bolt", "set": "m11", "set_name": "Magic 2011", "collector_number": "149",
    "rarity": "common", "layout": "normal", "mana_cost": "{R}", "cmc": 1.0, "type_line": "Instant",
    "oracle_text": "Lightning Bolt deals 3 damage to any target.", "colors": ["R"], "color_identity": ["R"],
    "keywords": [], "legalities": {"modern": "legal"}, "prices": {"usd": "1.00"},
    "image_uris": {"normal": "https://cards.scryfall.io/normal/bolt.jpg"},
    "scryfall_uri": "https://scryfall.com/card/m11/149",
}
DFC = {
    "object": "card", "id": "dfc-id", "name": "Delver of Secrets // Insectile Aberration", "set": "isd",
    "layout": "transform",
    "card_faces": [
        {"name": "Delver of Secrets", "mana_cost": "{U}", "image_uris": {"normal": "https://img/front.jpg"}},
        {"name": "Insectile Aberration", "mana_cost": "", "image_uris": {"normal": "https://img/back.jpg"}},
    ],
}
NOT_FOUND = {"object": "error", "status": 404, "code": "not_found", "details": "No cards found matching that name."}
BAD_QUERY = {"object": "error", "status": 400, "code": "bad_request", "details": "All of your terms were ignored."}


@pytest.fixture
def stub(monkeypatch):
    responses = {}

    def fake_fetch_raw(self, url, cache_key=None, **kwargs):
        for needle, payload in responses.items():
            if needle in url:
                if isinstance(payload, Exception):
                    raise payload
                if payload.get("object") == "error":
                    raise ScryfallError(payload, payload["details"])
                return payload
        raise AssertionError(f"unexpected Scryfall URL {url}")

    monkeypatch.setattr(ScrythonRequestHandler, "_fetch_raw", fake_fetch_raw)
    return responses


@pytest.fixture
def client():
    return Decksmith().app.test_client()


def test_fuzzy_returns_card_json(stub, client):
    stub["/cards/named"] = BOLT
    r = client.get("/api/card/fuzzy/lightnin bolt")
    assert r.status_code == 200
    body = r.get_json()
    assert body["scryfall_id"] == BOLT["id"]
    assert body["name"] == "Lightning Bolt"
    assert body["set"] == "m11"
    assert body["image_uris"]["normal"].endswith("bolt.jpg")
    assert r.headers["Access-Control-Allow-Origin"] == "*"


def test_exact_not_found_is_404_json(stub, client):
    stub["/cards/named"] = NOT_FOUND
    r = client.get("/api/card/exact/Not A Card")
    assert r.status_code == 404
    assert r.get_json()["error"] == "not_found"


def test_code_number_and_dfc_image_fallback(stub, client):
    stub["/cards/isd/51"] = DFC
    r = client.get("/api/card/code/isd/51")
    assert r.status_code == 200
    body = r.get_json()
    assert body["image_uris"]["normal"] == "https://img/front.jpg"
    assert [f["name"] for f in body["card_faces"]] == ["Delver of Secrets", "Insectile Aberration"]


def test_scryfall_down_is_502(stub, client):
    stub["/cards/named"] = OSError("connection refused")
    r = client.get("/api/card/fuzzy/bolt")
    assert r.status_code == 502
    assert r.get_json()["error"] == "scryfall_unavailable"


def test_search(stub, client):
    stub["/cards/search"] = {"object": "list", "total_cards": 2, "has_more": False, "data": [BOLT, DFC]}
    r = client.get("/api/search?q=c:red&order=cmc")
    assert r.status_code == 200
    body = r.get_json()
    assert body["total_cards"] == 2
    assert [c["name"] for c in body["data"]][0] == "Lightning Bolt"


def test_search_no_matches_is_empty(stub, client):
    stub["/cards/search"] = NOT_FOUND
    r = client.get("/api/search?q=zzzz")
    assert r.status_code == 200
    assert r.get_json()["data"] == []


def test_search_bad_query_and_missing_q(stub, client):
    stub["/cards/search"] = BAD_QUERY
    assert client.get("/api/search?q=:::").status_code == 400
    assert client.get("/api/search").status_code == 400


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
    assert response.get_json()["error"] == "invalid_request"


def test_bracket_route_returns_report(client, monkeypatch):
    monkeypatch.setattr(decksmith_module, "calculate_bracket", lambda c, m: {"bracket": 3, "bracket_name": "Clash"})
    response = client.post("/api/deck/bracket", json={"commanders": ["X"], "cards": ["Y"]})
    assert response.status_code == 200
    assert response.get_json()["bracket"] == 3
