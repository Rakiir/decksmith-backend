"""User accounts: email/password sign-up and login, and Google sign-in.

Needs decksmith-db's 05-users-auth.sql migration (nullable password_hash, google_sub column).
"""

import re
import secrets

import psycopg
from werkzeug.security import check_password_hash, generate_password_hash

from .db import Database

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USER_COLUMNS = "id, name, username, email, (password_hash IS NOT NULL) AS has_password, " \
               "(google_sub IS NOT NULL) AS has_google, created_at"

# A real hash to compare against when the email is unknown, so a failed login takes the same
# time whether or not the account exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


class AuthError(Exception):
    """Wrong credentials or a rejected token. Maps to 401."""


class AccountExists(Exception):
    """Sign-up with an email that already has an account. Maps to 409."""


class InvalidInput(Exception):
    """Bad sign-up or login input. Maps to 400."""


def normalize_email(value) -> str:
    if not isinstance(value, str) or not EMAIL_RE.match(value.strip()):
        raise InvalidInput("Enter a valid email address.")
    email = value.strip().lower()
    if len(email) > 255:
        raise InvalidInput("Email address is too long.")
    return email


def check_password(value) -> str:
    if not isinstance(value, str) or len(value) < MIN_PASSWORD_LENGTH:
        raise InvalidInput(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(value) > MAX_PASSWORD_LENGTH:
        raise InvalidInput(f"Password must be at most {MAX_PASSWORD_LENGTH} characters.")
    return value


def _display_name(name, email: str) -> str:
    if isinstance(name, str) and name.strip():
        return name.strip()[:100]
    return email.split("@", 1)[0][:100]


def _username_base(email: str) -> str:
    base = re.sub(r"[^a-z0-9_.-]", "", email.split("@", 1)[0].lower())[:40]
    return base or "user"


def _public(row: dict | None) -> dict | None:
    if row is None:
        return None
    user = dict(row)
    user["created_at"] = user["created_at"].isoformat()
    return user


class UserStore:
    def __init__(self, db: Database):
        self.db = db

    def get(self, user_id: int) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE id = %s", (user_id,)).fetchone()
        return _public(row)

    def register(self, email, password, name=None) -> dict:
        email = normalize_email(email)
        password_hash = generate_password_hash(check_password(password))
        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT id FROM users WHERE LOWER(email) = %s", (email,)
            ).fetchone()
            if existing:
                raise AccountExists("An account with that email already exists. Log in instead.")
            return _public(self._insert(conn, email, _display_name(name, email), password_hash, None))

    def authenticate(self, email, password) -> dict:
        if not isinstance(email, str) or not isinstance(password, str):
            raise InvalidInput("Email and password are required.")
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {USER_COLUMNS}, password_hash FROM users WHERE LOWER(email) = %s",
                (email.strip().lower(),),
            ).fetchone()
        stored = row["password_hash"] if row and row["password_hash"] else None
        ok = check_password_hash(stored or _DUMMY_HASH, password)
        if not (row and stored and ok):
            raise AuthError("Wrong email or password.")
        row.pop("password_hash")
        return _public(row)

    def login_google(self, claims: dict) -> dict:
        """Find or create the user for verified Google ID token claims."""
        sub = claims.get("sub")
        email = claims.get("email")
        if not sub or not email:
            raise AuthError("Google did not share an email address.")
        email = email.strip().lower()
        with self.db.connection() as conn:
            row = conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE google_sub = %s", (sub,)).fetchone()
            if row:
                return _public(row)
            existing = conn.execute(
                "SELECT id FROM users WHERE LOWER(email) = %s FOR UPDATE", (email,)
            ).fetchone()
            if existing:
                # Only link to an existing account when Google vouches for the address.
                if not claims.get("email_verified"):
                    raise AuthError("That Google account's email is not verified.")
                row = conn.execute(
                    f"UPDATE users SET google_sub = %s WHERE id = %s RETURNING {USER_COLUMNS}",
                    (sub, existing["id"]),
                ).fetchone()
                return _public(row)
            return _public(self._insert(conn, email, _display_name(claims.get("name"), email), None, sub))

    def _insert(self, conn, email, name, password_hash, google_sub) -> dict:
        base = _username_base(email)
        for attempt in range(10):
            username = base if attempt == 0 else f"{base}{secrets.randbelow(100000)}"
            try:
                with conn.transaction():
                    return conn.execute(
                        f"""
                        INSERT INTO users (name, username, email, password_hash, google_sub)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {USER_COLUMNS}
                        """,
                        (name, username, email, password_hash, google_sub),
                    ).fetchone()
            except psycopg.errors.UniqueViolation as e:
                if e.diag.constraint_name and "username" in e.diag.constraint_name:
                    continue
                raise AccountExists("An account with that email already exists. Log in instead.")
        raise RuntimeError("could not pick a free username")
