"""Deck and deck card storage backed by the Postgres schema in Rakiir/decksmith-db."""

import os
import uuid
from datetime import datetime

from .db import Database

DECK_FORMATS = ("commander", "pauper")
CARD_BOARDS = ("commander", "main", "sideboard", "considering")
DECK_TEXT_FIELDS = ("title", "description", "primer")

DEFAULT_USER = {
    "username": os.environ.get("DECKSMITH_DEFAULT_USER", "default"),
    "name": "Default User",
    "email": "default@decksmith.local",
    # Not a valid hash, so nobody can log in as this user once auth exists.
    "password_hash": "!",
}


class DeckNotFound(Exception):
    pass


class ValidationError(Exception):
    pass


# --- validation ------------------------------------------------------------


def _text(value, field, required=False):
    if value is None:
        if required:
            raise ValidationError(f"'{field}' is required")
        return None
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a string")
    if required and not value.strip():
        raise ValidationError(f"'{field}' must not be empty")
    return value


def _format(value):
    if value not in DECK_FORMATS:
        raise ValidationError(f"'format' must be one of {', '.join(DECK_FORMATS)}")
    return value


def _board(value):
    if value is None:
        return "main"
    if value not in CARD_BOARDS:
        raise ValidationError(f"'board' must be one of {', '.join(CARD_BOARDS)}")
    return value


def _quantity(value):
    if value is None:
        return 1
    # bool is a subclass of int, so rule it out explicitly.
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError("'quantity' must be a whole number of at least 1")
    return value


def _scryfall_id(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        raise ValidationError(f"'scryfall_id' must be a UUID, got {value!r}")


def parse_card(data) -> dict:
    if not isinstance(data, dict):
        raise ValidationError("each card must be an object")
    return {
        "scryfall_id": _scryfall_id(data.get("scryfall_id")),
        "quantity": _quantity(data.get("quantity")),
        "board": _board(data.get("board")),
    }


def parse_cards(data) -> list[dict]:
    """Parse a card list, merging repeats of the same card and board by adding quantities."""
    if not isinstance(data, list):
        raise ValidationError("'cards' must be a list")
    merged: dict[tuple, dict] = {}
    for item in data:
        card = parse_card(item)
        key = (card["scryfall_id"], card["board"])
        if key in merged:
            merged[key]["quantity"] += card["quantity"]
        else:
            merged[key] = card
    return list(merged.values())


TAG_NAME_MAX = 50


def parse_tag_name(data) -> str:
    """Return a cleaned tag name from a {"name": ...} body or a bare string."""
    value = data.get("name") if isinstance(data, dict) else data
    if not isinstance(value, str):
        raise ValidationError("'name' must be a string")
    name = " ".join(value.split())
    if not name:
        raise ValidationError("'name' must not be empty")
    if len(name) > TAG_NAME_MAX:
        raise ValidationError(f"'name' must be at most {TAG_NAME_MAX} characters")
    return name


def _tag_id(value) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        raise ValidationError(f"tag id must be a number, got {value!r}")


def parse_new_deck(data) -> dict:
    if not isinstance(data, dict):
        raise ValidationError("request body must be a JSON object")
    deck = {
        "title": _text(data.get("title"), "title", required=True),
        "description": _text(data.get("description"), "description"),
        "primer": _text(data.get("primer"), "primer"),
        "format": _format(data.get("format")),
    }
    cards = parse_cards(data.get("cards", []))
    _check_boards_fit_format(deck["format"], cards)
    return {"deck": deck, "cards": cards}


def parse_deck_update(data) -> dict:
    if not isinstance(data, dict):
        raise ValidationError("request body must be a JSON object")
    changes = {}
    for field in DECK_TEXT_FIELDS:
        if field in data:
            changes[field] = _text(data[field], field, required=(field == "title"))
    if "format" in data:
        changes["format"] = _format(data["format"])
    unknown = set(data) - set(DECK_TEXT_FIELDS) - {"format"}
    if unknown:
        raise ValidationError(f"unknown field(s): {', '.join(sorted(unknown))}")
    return changes


def _check_boards_fit_format(deck_format, cards):
    if deck_format != "commander" and any(c["board"] == "commander" for c in cards):
        raise ValidationError("only commander decks can have cards in the 'commander' board")


# --- serialisation ---------------------------------------------------------


def _json_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _row(row: dict) -> dict:
    return {k: _json_value(v) for k, v in row.items()}


# --- store -----------------------------------------------------------------

DECK_COLUMNS = "d.id, d.title, d.description, d.primer, d.format::text AS format, d.created_at, d.updated_at"
CARD_COLUMNS = "scryfall_id, quantity, board::text AS board"
BOARD_ORDER = "array_position(ARRAY['commander','main','sideboard','considering']::card_board[], board)"


TAG_COLUMNS = "t.id, t.name"


class DeckStore:
    def __init__(self, db: Database):
        self.db = db
        self._user_id: int | None = None

    # Users ------------------------------------------------------------------

    def default_user_id(self) -> int:
        """Return the id of the single default user, creating the row if needed."""
        if self._user_id is None:
            with self.db.connection() as conn:
                row = conn.execute(
                    """
                    INSERT INTO users (name, username, email, password_hash)
                    VALUES (%(name)s, %(username)s, %(email)s, %(password_hash)s)
                    ON CONFLICT (username) DO UPDATE SET username = EXCLUDED.username
                    RETURNING id
                    """,
                    DEFAULT_USER,
                ).fetchone()
            self._user_id = row["id"]
        return self._user_id

    # Decks ------------------------------------------------------------------

    def list_decks(self) -> list[dict]:
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {DECK_COLUMNS},
                       COALESCE(SUM(c.quantity) FILTER (WHERE c.board IN ('commander', 'main')), 0)::int
                           AS card_count
                FROM decks d
                LEFT JOIN cards c ON c.deck_id = d.id
                WHERE d.user_id = %s
                GROUP BY d.id
                ORDER BY d.updated_at DESC, d.id DESC
                """,
                (user_id,),
            ).fetchall()
        return [_row(r) for r in rows]

    def get_deck(self, deck_id: int) -> dict:
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            deck = self._fetch_deck(conn, user_id, deck_id)
            deck["cards"] = self._fetch_cards(conn, deck_id)
            deck["tags"] = self._fetch_tags(conn, deck_id)
        return deck

    def create_deck(self, data) -> dict:
        parsed = parse_new_deck(data)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            row = conn.execute(
                """
                INSERT INTO decks (user_id, title, description, primer, format)
                VALUES (%(user_id)s, %(title)s, %(description)s, %(primer)s, %(format)s)
                RETURNING id
                """,
                {"user_id": user_id, **parsed["deck"]},
            ).fetchone()
            self._insert_cards(conn, row["id"], parsed["cards"])
        return self.get_deck(row["id"])

    def update_deck(self, deck_id: int, data) -> dict:
        changes = parse_deck_update(data)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            current = self._fetch_deck(conn, user_id, deck_id, lock=True)
            if changes:
                new_format = changes.get("format", current["format"])
                if new_format != "commander":
                    has_commander = conn.execute(
                        "SELECT 1 FROM cards WHERE deck_id = %s AND board = 'commander' LIMIT 1",
                        (deck_id,),
                    ).fetchone()
                    if has_commander:
                        raise ValidationError(
                            "move or remove the cards in the 'commander' board before changing the format"
                        )
                assignments = ", ".join(f"{field} = %({field})s" for field in changes)
                conn.execute(
                    f"UPDATE decks SET {assignments} WHERE id = %(id)s",
                    {**changes, "id": deck_id},
                )
        return self.get_deck(deck_id)

    def delete_deck(self, deck_id: int) -> None:
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM decks WHERE id = %s AND user_id = %s RETURNING id",
                (deck_id, user_id),
            ).fetchone()
        if not deleted:
            raise DeckNotFound(deck_id)

    # Cards ------------------------------------------------------------------

    def list_cards(self, deck_id: int) -> list[dict]:
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id)
            return self._fetch_cards(conn, deck_id)

    def replace_cards(self, deck_id: int, data) -> dict:
        """Replace the whole card list of a deck, e.g. when the deck editor saves."""
        cards = parse_cards(data.get("cards") if isinstance(data, dict) else data)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            deck = self._fetch_deck(conn, user_id, deck_id, lock=True)
            _check_boards_fit_format(deck["format"], cards)
            conn.execute("DELETE FROM cards WHERE deck_id = %s", (deck_id,))
            self._insert_cards(conn, deck_id, cards)
            self._prune_card_tags(conn, deck_id)
            self._touch(conn, deck_id)
        return self.get_deck(deck_id)

    def set_card(self, deck_id: int, scryfall_id, data) -> dict:
        """Set the quantity of one card in one board, adding the card if it is not there yet."""
        if not isinstance(data, dict):
            raise ValidationError("request body must be a JSON object")
        card = parse_card({**data, "scryfall_id": scryfall_id})
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            deck = self._fetch_deck(conn, user_id, deck_id, lock=True)
            _check_boards_fit_format(deck["format"], [card])
            row = conn.execute(
                f"""
                INSERT INTO cards (deck_id, scryfall_id, quantity, board)
                VALUES (%(deck_id)s, %(scryfall_id)s, %(quantity)s, %(board)s)
                ON CONFLICT (deck_id, scryfall_id, board) DO UPDATE SET quantity = EXCLUDED.quantity
                RETURNING {CARD_COLUMNS}
                """,
                {"deck_id": deck_id, **card},
            ).fetchone()
            self._touch(conn, deck_id)
            tags = self._card_tag_names(conn, deck_id).get(card["scryfall_id"], [])
        return {**_row(row), "tags": tags}

    def remove_card(self, deck_id: int, scryfall_id, board=None) -> None:
        """Remove a card from one board, or from every board when board is None."""
        sid = _scryfall_id(scryfall_id)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            if board is None:
                cur = conn.execute(
                    "DELETE FROM cards WHERE deck_id = %s AND scryfall_id = %s", (deck_id, sid)
                )
            else:
                cur = conn.execute(
                    "DELETE FROM cards WHERE deck_id = %s AND scryfall_id = %s AND board = %s",
                    (deck_id, sid, _board(board)),
                )
            if cur.rowcount == 0:
                raise DeckNotFound(f"card {sid} is not in deck {deck_id}")
            self._prune_card_tags(conn, deck_id)
            self._touch(conn, deck_id)

    # Tags -------------------------------------------------------------------
    #
    # Tags belong to one deck. A tag is put on a card (by scryfall_id) in that deck and
    # applies to it in every board. Tags on cards that leave the deck are dropped, but the
    # tag itself stays in the deck's list until it is deleted.

    def list_tags(self, deck_id: int) -> list[dict]:
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id)
            return self._fetch_tags(conn, deck_id)

    def create_tag(self, deck_id: int, data) -> tuple[dict, bool]:
        """Create a tag, or return the existing one with the same name. Returns (tag, created)."""
        name = parse_tag_name(data)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            tag, created = self._get_or_create_tag(conn, deck_id, name)
            if created:
                self._touch(conn, deck_id)
        return tag, created

    def rename_tag(self, deck_id: int, tag_id, data) -> dict:
        name = parse_tag_name(data)
        tid = _tag_id(tag_id)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            self._fetch_tag(conn, deck_id, tid)
            clash = conn.execute(
                "SELECT id FROM deck_tags WHERE deck_id = %s AND lower(name) = lower(%s) AND id <> %s",
                (deck_id, name, tid),
            ).fetchone()
            if clash:
                raise ValidationError(f"this deck already has a tag named '{name}'")
            conn.execute("UPDATE deck_tags SET name = %s WHERE id = %s", (name, tid))
            self._touch(conn, deck_id)
            return self._fetch_tag(conn, deck_id, tid)

    def delete_tag(self, deck_id: int, tag_id) -> None:
        tid = _tag_id(tag_id)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            self._fetch_tag(conn, deck_id, tid)
            conn.execute("DELETE FROM deck_tags WHERE id = %s", (tid,))
            self._touch(conn, deck_id)

    def tag_card(self, deck_id: int, scryfall_id, tag_id=None, data=None) -> dict:
        """Put a tag on a card. Pass tag_id for an existing tag, or {"name": ...} in data to
        use the deck's tag of that name, creating it if needed. Returns the deck."""
        sid = _scryfall_id(scryfall_id)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            self._require_card(conn, deck_id, sid)
            if tag_id is not None:
                tag = self._fetch_tag(conn, deck_id, _tag_id(tag_id))
            else:
                tag, _ = self._get_or_create_tag(conn, deck_id, parse_tag_name(data))
            conn.execute(
                "INSERT INTO card_tags (tag_id, scryfall_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (tag["id"], sid),
            )
            self._touch(conn, deck_id)
        return self.get_deck(deck_id)

    def untag_card(self, deck_id: int, scryfall_id, tag_id) -> dict:
        sid = _scryfall_id(scryfall_id)
        tid = _tag_id(tag_id)
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            self._fetch_tag(conn, deck_id, tid)
            cur = conn.execute(
                "DELETE FROM card_tags WHERE tag_id = %s AND scryfall_id = %s", (tid, sid)
            )
            if cur.rowcount == 0:
                raise DeckNotFound(f"card {sid} does not have tag {tid}")
            self._touch(conn, deck_id)
        return self.get_deck(deck_id)

    def autotag(self, deck_id: int, data=None, suggest=None) -> dict:
        """Tag the deck's cards from Scryfall's Tagger tags (Ramp, Card draw, Protection,
        Removal). Pass {"scryfall_ids": [...]} to tag only those cards. Only adds tags; tags
        someone removed by hand come back only when auto-tag runs on that card again.
        Returns {"deck": deck, "added": {tag name: number of cards newly tagged}}."""
        from .autotag import suggest_tags

        suggest = suggest or suggest_tags
        only = None
        if isinstance(data, dict) and data.get("scryfall_ids") is not None:
            if not isinstance(data["scryfall_ids"], list):
                raise ValidationError("'scryfall_ids' must be a list")
            only = {_scryfall_id(s) for s in data["scryfall_ids"]}
        user_id = self.default_user_id()
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id)
            in_deck = {
                r["scryfall_id"]
                for r in conn.execute("SELECT DISTINCT scryfall_id FROM cards WHERE deck_id = %s", (deck_id,))
            }
        targets = sorted(in_deck & only if only is not None else in_deck, key=str)

        # Scryfall is called outside the transaction; cards removed meanwhile are skipped below.
        suggestions = suggest(targets) if targets else {}

        added = {}
        with self.db.connection() as conn:
            self._fetch_deck(conn, user_id, deck_id, lock=True)
            present = {
                str(r["scryfall_id"])
                for r in conn.execute("SELECT DISTINCT scryfall_id FROM cards WHERE deck_id = %s", (deck_id,))
            }
            for name, sids in suggestions.items():
                sids = [s for s in sids if str(s) in present]
                if not sids:
                    continue
                tag, _ = self._get_or_create_tag(conn, deck_id, name)
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO card_tags (tag_id, scryfall_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        [(tag["id"], _scryfall_id(s)) for s in sids],
                    )
                    # executemany's rowcount is the total across rows.
                    added[tag["name"]] = max(cur.rowcount, 0)
            if any(added.values()):
                self._touch(conn, deck_id)
        return {"deck": self.get_deck(deck_id), "added": added}

    # Helpers ----------------------------------------------------------------

    def _fetch_tags(self, conn, deck_id) -> list[dict]:
        rows = conn.execute(
            f"""
            SELECT {TAG_COLUMNS}, COUNT(ct.scryfall_id)::int AS card_count
            FROM deck_tags t
            LEFT JOIN card_tags ct ON ct.tag_id = t.id
            WHERE t.deck_id = %s
            GROUP BY t.id
            ORDER BY lower(t.name), t.id
            """,
            (deck_id,),
        ).fetchall()
        return [_row(r) for r in rows]

    def _fetch_tag(self, conn, deck_id, tag_id) -> dict:
        row = conn.execute(
            f"""
            SELECT {TAG_COLUMNS}, COUNT(ct.scryfall_id)::int AS card_count
            FROM deck_tags t
            LEFT JOIN card_tags ct ON ct.tag_id = t.id
            WHERE t.id = %s AND t.deck_id = %s
            GROUP BY t.id
            """,
            (tag_id, deck_id),
        ).fetchone()
        if not row:
            raise DeckNotFound(f"tag {tag_id} not found in deck {deck_id}")
        return _row(row)

    def _get_or_create_tag(self, conn, deck_id, name) -> tuple[dict, bool]:
        existing = conn.execute(
            "SELECT id FROM deck_tags WHERE deck_id = %s AND lower(name) = lower(%s)",
            (deck_id, name),
        ).fetchone()
        if existing:
            return self._fetch_tag(conn, deck_id, existing["id"]), False
        row = conn.execute(
            "INSERT INTO deck_tags (deck_id, name) VALUES (%s, %s) RETURNING id",
            (deck_id, name),
        ).fetchone()
        return self._fetch_tag(conn, deck_id, row["id"]), True

    def _require_card(self, conn, deck_id, sid) -> None:
        row = conn.execute(
            "SELECT 1 FROM cards WHERE deck_id = %s AND scryfall_id = %s LIMIT 1", (deck_id, sid)
        ).fetchone()
        if not row:
            raise DeckNotFound(f"card {sid} is not in deck {deck_id}")

    def _card_tag_names(self, conn, deck_id) -> dict:
        rows = conn.execute(
            """
            SELECT ct.scryfall_id, t.name
            FROM card_tags ct JOIN deck_tags t ON t.id = ct.tag_id
            WHERE t.deck_id = %s
            ORDER BY lower(t.name)
            """,
            (deck_id,),
        ).fetchall()
        names: dict = {}
        for r in rows:
            names.setdefault(r["scryfall_id"], []).append(r["name"])
        return names

    def _prune_card_tags(self, conn, deck_id) -> None:
        """Drop tags from cards that are no longer in the deck."""
        conn.execute(
            """
            DELETE FROM card_tags ct
            USING deck_tags t
            WHERE ct.tag_id = t.id AND t.deck_id = %(deck_id)s
              AND NOT EXISTS (
                  SELECT 1 FROM cards c WHERE c.deck_id = %(deck_id)s AND c.scryfall_id = ct.scryfall_id
              )
            """,
            {"deck_id": deck_id},
        )

    def _fetch_deck(self, conn, user_id, deck_id, lock=False) -> dict:
        row = conn.execute(
            f"SELECT {DECK_COLUMNS} FROM decks d WHERE d.id = %s AND d.user_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (deck_id, user_id),
        ).fetchone()
        if not row:
            raise DeckNotFound(f"deck {deck_id} not found")
        return _row(row)

    def _fetch_cards(self, conn, deck_id) -> list[dict]:
        rows = conn.execute(
            f"SELECT {CARD_COLUMNS} FROM cards WHERE deck_id = %s ORDER BY {BOARD_ORDER}, scryfall_id",
            (deck_id,),
        ).fetchall()
        tags = self._card_tag_names(conn, deck_id)
        return [{**_row(r), "tags": tags.get(r["scryfall_id"], [])} for r in rows]

    def _insert_cards(self, conn, deck_id, cards) -> None:
        if not cards:
            return
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO cards (deck_id, scryfall_id, quantity, board) "
                "VALUES (%(deck_id)s, %(scryfall_id)s, %(quantity)s, %(board)s)",
                [{"deck_id": deck_id, **c} for c in cards],
            )

    def _touch(self, conn, deck_id) -> None:
        # The decks trigger sets updated_at, so any UPDATE marks the deck as changed.
        conn.execute("UPDATE decks SET updated_at = NOW() WHERE id = %s", (deck_id,))
