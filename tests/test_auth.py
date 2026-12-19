"""Login tests. Need a Postgres database with the decksmith-db schema (01-05);
point TEST_DATABASE_URL at it. They empty the users, decks and cards tables."""

import os

import pytest

from decksmith_backend.users import AuthError, InvalidInput, check_password, normalize_email

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


def test_input_checks():
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"
    for bad in [None, "", "alice", "a@b", "a b@c.d"]:
        with pytest.raises(InvalidInput):
            normalize_email(bad)
    with pytest.raises(InvalidInput):
        check_password("short")


GOOGLE_TOKENS = {
    "alice-token": {"iss": "accounts.google.com", "sub": "g-alice", "email": "Alice@example.com",
                    "email_verified": True, "name": "Alice A"},
    "unverified": {"iss": "accounts.google.com", "sub": "g-eve", "email": "alice@example.com",
                   "email_verified": False},
    "new-user": {"iss": "accounts.google.com", "sub": "g-carol", "email": "carol@example.com",
                 "email_verified": True, "name": "Carol"},
}


def fake_verifier(token, client_id):
    assert client_id == "test-client-id"
    if token not in GOOGLE_TOKENS:
        raise AuthError("Google sign-in failed: bad token")
    return GOOGLE_TOKENS[token]


@pytest.fixture
def client(monkeypatch):
    from decksmith_backend.db import Database
    from decksmith_backend.decks import DeckStore
    from decksmith_backend.decksmith import Decksmith

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    db = Database(TEST_DATABASE_URL)
    with db.connection() as conn:
        conn.execute("TRUNCATE users, decks, cards RESTART IDENTITY CASCADE")
    app = Decksmith(DeckStore(db), google_verifier=fake_verifier).app
    app.testing = True
    yield app.test_client()
    db.close()


@needs_db
def test_register_login_logout(client):
    assert client.get("/api/auth/me").status_code == 401

    res = client.post("/api/auth/register", json={"email": "Alice@Example.com", "password": "correct horse"})
    assert res.status_code == 201
    assert res.json["email"] == "alice@example.com"
    assert res.json["name"] == "alice"
    assert res.json["has_password"] is True
    assert "password_hash" not in res.json
    cookie = res.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie

    assert client.get("/api/auth/me").json["email"] == "alice@example.com"
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    assert client.post("/api/auth/register", json={"email": "alice@example.com", "password": "another one"}).status_code == 409
    assert client.post("/api/auth/register", json={"email": "bob@example.com", "password": "short"}).status_code == 400
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong pass"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever1"}).status_code == 401
    assert client.post("/api/auth/login", data="nope").status_code == 400

    res = client.post("/api/auth/login", json={"email": "ALICE@example.com", "password": "correct horse"})
    assert res.status_code == 200
    assert client.get("/api/auth/me").json["id"] == res.json["id"]


@needs_db
def test_google_login(client):
    assert client.get("/api/auth/config").json == {"google_client_id": "test-client-id"}

    alice = client.post("/api/auth/register", json={"email": "alice@example.com", "password": "correct horse"}).json
    client.post("/api/auth/logout")

    # An unverified Google email must not take over the existing account.
    assert client.post("/api/auth/google", json={"credential": "unverified"}).status_code == 401
    assert client.post("/api/auth/google", json={"credential": "forged"}).status_code == 401
    assert client.post("/api/auth/google", json={}).status_code == 400

    # A verified one links to it, and password login still works.
    res = client.post("/api/auth/google", json={"credential": "alice-token"})
    assert res.status_code == 200
    assert res.json["id"] == alice["id"]
    assert res.json["has_google"] is True and res.json["has_password"] is True

    # A new Google user gets an account without a password.
    client.post("/api/auth/logout")
    carol = client.post("/api/auth/google", json={"credential": "new-user"}).json
    assert carol["name"] == "Carol" and carol["has_password"] is False
    assert client.post("/api/auth/google", json={"credential": "new-user"}).json["id"] == carol["id"]
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": "carol@example.com", "password": "anything1"}).status_code == 401


@needs_db
def test_google_not_configured(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    assert client.get("/api/auth/config").json == {"google_client_id": None}
    assert client.post("/api/auth/google", json={"credential": "alice-token"}).status_code == 404
