# Decksmith Backend

Flask API for the Decksmith deck builder. Card data comes from Scryfall; decks are stored in the
Postgres database from [decksmith-db](https://github.com/Rakiir/decksmith-db).

## Running

```bash
# Start Postgres from the decksmith-db repo first: docker compose up -d
./scripts/run.sh --env dev
```

### Configuration

| Variable                 | Default                                            | Purpose |
|--------------------------|----------------------------------------------------|---------|
| `DATABASE_URL`           | `postgresql://admin:admin123@localhost:5432/mydb`  | Postgres connection (matches decksmith-db's docker compose) |
| `DATABASE_POOL_SIZE`     | `4`                                                | Max pooled connections |
| `DECKSMITH_DEFAULT_USER` | `default`                                          | Username that owns every deck until accounts exist. Created on first use. |

The deck endpoints need decksmith-db's `04-cards-board-key-commander-quantity.sql` migration.

## Deck API

All decks belong to the single default user for now. Errors come back as `{"error": "..."}`
with status 400 (bad input), 404 (no such deck or card) or 503 (database unreachable).

| Method   | Path                                      | Body                                                   | Returns |
|----------|-------------------------------------------|--------------------------------------------------------|---------|
| `GET`    | `/api/decks`                              |                                                        | Deck summaries with `card_count` (commander + main) |
| `POST`   | `/api/decks`                              | `{title, format, description?, primer?, cards?}`       | `201` and the deck with `cards` |
| `GET`    | `/api/decks/<id>`                         |                                                        | Deck with `cards` |
| `PATCH`  | `/api/decks/<id>`                         | Any of `title, description, primer, format`            | Deck with `cards` |
| `DELETE` | `/api/decks/<id>`                         |                                                        | `204` |
| `GET`    | `/api/decks/<id>/cards`                   |                                                        | Card list |
| `PUT`    | `/api/decks/<id>/cards`                   | `{cards: [...]}` or `[...]`, replaces the whole list    | Deck with `cards` |
| `PUT`    | `/api/decks/<id>/cards/<scryfall_id>`     | `{quantity?, board?}`, sets that card's quantity in that board | The card |
| `DELETE` | `/api/decks/<id>/cards/<scryfall_id>`     | Optional `?board=sideboard`; without it, removes the card from every board | `204` |

- `format`: `commander` or `pauper`.
- A card is `{scryfall_id, quantity, board}`. `quantity` defaults to 1 and must be at least 1;
  `board` defaults to `main` and is one of `commander`, `main`, `sideboard`, `considering`.
- The same card can be in several boards at once. The `commander` board is only allowed in
  commander decks. Repeats of a card and board in one request are added together.

## Tests

```bash
uv run pytest                                    # validation tests only
TEST_DATABASE_URL=postgresql://admin:admin123@localhost:5432/decksmith_test uv run pytest
```

The API tests empty the `users`, `decks` and `cards` tables, so point `TEST_DATABASE_URL` at a
throwaway database that has the decksmith-db schema loaded.
