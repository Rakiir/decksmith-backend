"""Login routes and the login_required guard.

The logged-in user's id is kept in Flask's signed session cookie (HttpOnly, SameSite=Lax).
The frontend is served from the same origin as /api (Vite proxy in dev, nginx in prod), so the
cookie is first-party and no CORS credentials are needed.
"""

import os
from datetime import timedelta
from functools import wraps

from flask import Flask, g, jsonify, request, session

from .users import AccountExists, AuthError, InvalidInput, UserStore

SESSION_DAYS = int(os.environ.get("DECKSMITH_SESSION_DAYS", "30"))


def google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def verify_google_token(token: str, client_id: str) -> dict:
    """Check a Google Identity Services ID token and return its claims."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(token, google_requests.Request(), client_id)
    except ValueError as e:
        raise AuthError(f"Google sign-in failed: {e}")
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise AuthError("Google sign-in failed: wrong issuer.")
    return claims


def _error(status, code, details):
    return jsonify({"error": code, "details": details}), status


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id:
            return _error(401, "unauthorized", "Log in to continue.")
        g.user_id = user_id
        return view(*args, **kwargs)

    return wrapper


def configure_sessions(app: Flask) -> None:
    secret = os.environ.get("DECKSMITH_SECRET_KEY", "")
    if not secret:
        print("WARNING: DECKSMITH_SECRET_KEY is not set; using a random key, so logins end on restart.")
        secret = os.urandom(32).hex()
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_NAME="decksmith_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("DECKSMITH_SECURE_COOKIES", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(days=SESSION_DAYS),
    )


def register_auth_routes(app: Flask, users: UserStore, google_verifier=verify_google_token) -> None:
    @app.errorhandler(AuthError)
    def auth_error(e):
        return _error(401, "unauthorized", str(e))

    @app.errorhandler(AccountExists)
    def account_exists(e):
        return _error(409, "account_exists", str(e))

    @app.errorhandler(InvalidInput)
    def invalid_input(e):
        return _error(400, "invalid_input", str(e))

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise InvalidInput("Request body must be a JSON object.")
        return data

    def start_session(user: dict):
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        return jsonify(user)

    @app.get("/api/auth/config")
    def auth_config():
        return jsonify({"google_client_id": google_client_id() or None})

    @app.get("/api/auth/me")
    def me():
        user_id = session.get("user_id")
        user = users.get(user_id) if user_id else None
        if not user:
            session.clear()
            return _error(401, "unauthorized", "Not logged in.")
        return jsonify(user)

    @app.post("/api/auth/register")
    def register():
        data = body()
        user = users.register(data.get("email"), data.get("password"), data.get("name"))
        return start_session(user), 201

    @app.post("/api/auth/login")
    def login():
        data = body()
        return start_session(users.authenticate(data.get("email"), data.get("password")))

    @app.post("/api/auth/google")
    def google_login():
        client_id = google_client_id()
        if not client_id:
            return _error(404, "not_configured", "Google sign-in is not set up on this server.")
        token = body().get("credential")
        if not isinstance(token, str) or not token:
            raise InvalidInput("'credential' is required.")
        return start_session(users.login_google(google_verifier(token, client_id)))

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return "", 204
