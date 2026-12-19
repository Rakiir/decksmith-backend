# Decksmith Backend

Flask API for the Decksmith deck builder. Card data comes from [Scryfall](https://scryfall.com/docs/api);
users and decks are stored in the Postgres database from [decksmith-db](https://github.com/Rakiir/decksmith-db).

This repo also holds the scripts that build and run the **whole app** (Postgres, backend and
[frontend](https://github.com/Rakiir/decksmith-frontend)) in Docker.

## Running the whole app in Docker

Check out the three repos side by side:

```bash
git clone https://github.com/Rakiir/decksmith-backend.git
git clone https://github.com/Rakiir/decksmith-frontend.git
git clone https://github.com/Rakiir/decksmith-db.git
cd decksmith-backend
```

```bash
./build.sh            # build dev and prod images (./build.sh dev or ./build.sh prod for one)
./run.sh dev          # hot reload: http://localhost:5173 (API :8080, Postgres :5432, localhost only)
./run.sh prod         # production build: http://localhost:8080, runs in the background
./run.sh prod --stop  # stop (data is kept); --logs to follow logs; --build to rebuild first
./run.sh dev --reset-db   # delete that mode's database (asks first)
```

- **dev** runs the Flask dev server and Vite with your `src/` folders mounted, so edits reload live.
- **prod** runs waitress behind nginx; nginx serves the built frontend and proxies `/api`, so the
  login cookie is first-party. The first `./run.sh prod` writes a random `DECKSMITH_SECRET_KEY` and
  `POSTGRES_PASSWORD` to `.env` (git-ignored). Keep that file.
- Dev and prod use separate databases (`decksmith-dev_pgdata` and `decksmith-prod_pgdata`). The schema
  scripts in decksmith-db run only when a database volume is first created; see that repo for applying
  newer scripts to an existing database.
- Settings live in `.env`; see [`.env.example`](.env.example). Set `DECKSMITH_FRONTEND_DIR` /
  `DECKSMITH_DB_DIR` if the other repos are somewhere else.

## Login

Users sign up and log in with email and password, or with Google. The session is a signed,
HttpOnly, SameSite=Lax cookie (`decksmith_session`, 30 days). Passwords are hashed with scrypt
(werkzeug).

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| `GET` | `/api/auth/config` | | `{google_client_id}`, `null` when Google sign-in is off |
| `POST` | `/api/auth/register` | `{email, password, name?}` | `201` and the user; logs in. `409` if the email is taken. Password: 8+ characters. |
| `POST` | `/api/auth/login` | `{email, password}` | The user, or `401` |
| `POST` | `/api/auth/google` | `{credential}` (Google ID token) | The user, created on first sign-in, or `401` |
| `GET` | `/api/auth/me` | | The logged-in user, or `401` |
| `POST` | `/api/auth/logout` | | `204` |

A user is `{id, name, username, email, has_password, has_google, created_at}`. Emails are
case-insensitive. Google sign-in links to an existing email/password account only when Google reports
the email as verified.

### Setting up Google sign-in

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), create (or pick) a
   project, set up the OAuth consent screen, then **Create credentials > OAuth client ID >
   Web application**.
2. Under **Authorized JavaScript origins** add every address you open the app at, e.g.
   `http://localhost:5173` (dev) and `http://localhost:8080` (prod), plus your real domain later.
   No redirect URI is needed.
3. Put the client ID in `.env` as `GOOGLE_CLIENT_ID=...apps.googleusercontent.com` and restart
   (`./run.sh prod --stop && ./run.sh prod`). The client ID is public; no client secret is used.

Without `GOOGLE_CLIENT_ID` the Google button is hidden and `/api/auth/google` returns `404`.

## Running the backend alone

```bash
# Postgres from the decksmith-db repo: docker compose up -d
./scripts/run.sh --env dev     # or: uv run decksmith-backend --env dev
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://admin:admin123@localhost:5432/mydb` | Postgres connection |
| `DATABASE_POOL_SIZE` | `4` | Max pooled connections |
| `DECKSMITH_SECRET_KEY` | random per start in dev | Signs login cookies. **Required** with `--env prod`. |
| `GOOGLE_CLIENT_ID` | *(empty)* | Turns on Google sign-in |
| `DECKSMITH_SECURE_COOKIES` | `false` | Set `true` when served over HTTPS |
| `DECKSMITH_SESSION_DAYS` | `30` | How long a login lasts |
| `DECKSMITH_HOST` | `0.0.0.0` | Bind address |
| `DECKSMITH_PORT` | `8080` | Port |
| `DECKSMITH_CORS_ORIGINS` | `*` | Comma-separated origins allowed to call `/api/*` |
| `SCRYFALL_API_URL` | `https://api.scryfall.com` | Scryfall API used by deck auto-tagging |

The database needs decksmith-db's scripts up to `06-deck-tags.sql`.

## Tests

```bash
uv run pytest                                    # offline tests only
TEST_DATABASE_URL=postgresql://admin:admin123@localhost:5432/decksmith_test uv run pytest
```

The database tests empty the `users`, `decks`, `cards`, `deck_tags` and `card_tags` tables, so point `TEST_DATABASE_URL` at a
throwaway database that has the decksmith-db schema loaded.

## Deck API

Every deck route needs a logged-in user (401 otherwise) and only sees that user's decks. Errors come back
as `{"error": <code>, "details": <message>}` with status 400 (bad input), 401 (not logged in), 404 (no such
deck, card or tag), 502 (auto-tag could not reach Scryfall) or 503 (database unreachable).

| Method   | Path                                      | Body                                                   | Returns |
|----------|-------------------------------------------|--------------------------------------------------------|---------|
| `GET`    | `/api/decks?format=pauper`                |                                                        | Deck summaries with `card_count` (commander + main). `format` is optional. |
| `POST`   | `/api/decks`                              | `{title, format, description?, primer?, cards?}`       | `201` and the deck with `cards` |
| `GET`    | `/api/decks/<id>`                         |                                                        | Deck with `cards` and `tags` |
| `PATCH`  | `/api/decks/<id>`                         | Any of `title, description, primer, format`            | Deck with `cards` |
| `DELETE` | `/api/decks/<id>`                         |                                                        | `204` |
| `GET`    | `/api/decks/<id>/cards`                   |                                                        | Card list |
| `PUT`    | `/api/decks/<id>/cards`                   | `{cards: [...]}` or `[...]`, replaces the whole list    | Deck with `cards` |
| `PUT`    | `/api/decks/<id>/cards/<scryfall_id>`     | `{quantity?, board?}`, sets that card's quantity in that board | The card |
| `DELETE` | `/api/decks/<id>/cards/<scryfall_id>`     | Optional `?board=sideboard`; without it, removes the card from every board | `204` |
| `GET`    | `/api/decks/<id>/tags`                    |                                                        | The deck's tags |
| `POST`   | `/api/decks/<id>/tags`                    | `{name}`                                               | `201` and the new tag, or `200` and the existing tag of that name |
| `PATCH`  | `/api/decks/<id>/tags/<tag_id>`           | `{name}`, renames the tag                               | The tag |
| `DELETE` | `/api/decks/<id>/tags/<tag_id>`           |                                                        | `204`, and the tag is removed from every card |
| `POST`   | `/api/decks/<id>/cards/<scryfall_id>/tags` | `{name}`, tags the card, creating the tag if the deck has none by that name | Deck with `cards` and `tags` |
| `PUT`    | `/api/decks/<id>/cards/<scryfall_id>/tags/<tag_id>` |                                              | Deck with `cards` and `tags` |
| `DELETE` | `/api/decks/<id>/cards/<scryfall_id>/tags/<tag_id>` |                                              | Deck with `cards` and `tags` |
| `POST`   | `/api/decks/<id>/autotag`                 | Optional `{scryfall_ids: [...]}`; without it, the whole deck | `{deck, added: {tag: cards newly tagged}}` |

- `format`: `commander` or `pauper`.
- A card is `{scryfall_id, quantity, board}`. `quantity` defaults to 1 and must be at least 1;
  `board` defaults to `main` and is one of `commander`, `main`, `sideboard`, `considering`.
- The same card can be in several boards at once. The `commander` board is only allowed in
  commander decks. Repeats of a card and board in one request are added together.
- Cards in responses also carry `tags`, a list of tag names, e.g.
  `{scryfall_id, quantity, board, tags: ["Ramp"]}`. `tags` is ignored when sent.
- Tags belong to one deck: a tag is `{id, name, card_count}`, names are unique per deck
  ignoring case and at most 50 characters. A tag applies to a card in every board it is in.
  When a card leaves the deck its tags are dropped, but the tag stays until it is deleted.
- Auto-tag looks up the cards' [Scryfall Tagger](https://tagger.scryfall.com) oracle tags and
  adds four deck tags: `Ramp` (`otag:ramp`), `Card draw` (`otag:draw`), `Protection`
  (`otag:protects-permanent` or `otag:protects-creature`) and `Removal` (`otag:removal`). It
  only adds tags, reusing a deck tag of the same name in any case. It makes one
  `/cards/collection` call per 75 cards and one search per tag per 20 distinct cards.

## Card endpoints


| Route | Returns |
| --- | --- |
| `GET /api/card/fuzzy/<name>` | One card, fuzzy name match |
| `GET /api/card/exact/<name>` | One card, exact name match |
| `GET /api/card/code/<set>/<number>` | One card by set code and collector number |
| `GET /api/search?q=<query>&page=1` | `{total_cards, has_more, page, data: [card], warnings}`. Supports Scryfall [search syntax](https://scryfall.com/docs/syntax) and the `unique`, `order`, `dir`, `include_extras`, `include_multilingual`, `include_variations` options. No matches returns an empty `data` list. |
| `GET /api/search/autocomplete?q=<text>` | List of card names |
| `GET /api/health` | `{"status": "ok"}` |

A card is returned as:

```json
{
  "scryfall_id": "...", "oracle_id": "...", "name": "Lightning Bolt",
  "set": "m11", "set_name": "Magic 2011", "collector_number": "149", "rarity": "common",
  "layout": "normal", "mana_cost": "{R}", "cmc": 1.0, "type_line": "Instant",
  "oracle_text": "...", "colors": ["R"], "color_identity": ["R"], "keywords": [],
  "power": null, "toughness": null, "loyalty": null, "defense": null,
  "legalities": {"commander": "legal", "...": "..."}, "prices": {"usd": "1.00", "...": "..."},
  "image_uris": {"small": "...", "normal": "...", "large": "...", "art_crop": "..."},
  "card_faces": [], "scryfall_uri": "..."
}
```

For double-faced cards, `image_uris` holds the front face's images and each entry in `card_faces` has its own.

Errors are JSON `{"error": <code>, "details": <message>}`: `404 not_found`, `400 invalid_query`, or `502 scryfall_unavailable`.

## Commander brackets and combos

Bracket rules follow the [December 14, 2026 Commander Brackets update](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026).

| Endpoint | Description |
|----------|-------------|
| `GET /api/gamechangers` | The Commander Game Changer list from Scryfall (`is:gamechanger`), with each card's category. Cached for 24 hours; `?refresh=true` refetches. |
| `POST /api/deck/combos` | Combos in the deck from [Commander Spellbook](https://backend.commanderspellbook.com/), with two-card infinite combos listed separately. |
| `POST /api/deck/bracket` | The deck's bracket (1–5), the reasons it can't go lower, its Game Changers, two-card combos, mass land denial and extra turn cards. |

Both `POST` endpoints take the deck as JSON. Errors use the same `{"error", "details"}` shape: `400 invalid_request` or `502`. A card is a name, or an object with a `name` or a `scryfall_id` and an optional `quantity`:

```json
{
  "commanders": ["Tasigur, the Golden Fang"],
  "cards": [
    "Thassa's Oracle",
    {"name": "Island", "quantity": 12},
    {"scryfall_id": "1b59533a-3e38-495d-873e-2f89fbd08494"}
  ]
}
```

How the bracket is picked:

- **5 Unlimited:** any mass land denial, more than 6 Game Changers, or more than 3 fast mana Game Changers.
- **4 High-Power:** more than 3 Game Changers, any fast mana Game Changer, a two-card infinite combo, or more than one extra turn card.
- **3 Clash:** 1 to 3 Game Changers, none of them fast mana.
- **2 Battlecruiser:** none of the above. Bracket 1 (Exhibition) has the same card limits, so it is noted as an option.

Mass land denial and extra turn cards come from Commander Spellbook's card classification. If Commander Spellbook can't be reached, the report says which checks did not run.
