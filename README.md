# Decksmith Backend

Flask API for the Decksmith frontend. Card data comes from the [Scryfall API](https://scryfall.com/docs/api);
decks are stored in the Postgres database from [decksmith-db](https://github.com/Rakiir/decksmith-db).

## Running

```bash
uv run decksmith-backend --env dev    # Flask dev server with reload
uv run decksmith-backend --env prod   # waitress
uv run pytest                         # offline tests (Scryfall is stubbed, deck API tests skipped)
TEST_DATABASE_URL=postgresql://... uv run pytest   # also run the deck API tests
```

The Docker image starts the prod server on port 8080.

| Env var | Default | Purpose |
| --- | --- | --- |
| `DECKSMITH_HOST` | `0.0.0.0` | Bind address |
| `DECKSMITH_PORT` | `8080` | Port |
| `DECKSMITH_CORS_ORIGINS` | `*` | Comma-separated origins allowed to call `/api/*` |
| `DATABASE_URL` | `postgresql://admin:admin123@localhost:5432/mydb` | Postgres connection (matches decksmith-db's docker compose) |
| `DATABASE_POOL_SIZE` | `4` | Max pooled database connections |
| `DECKSMITH_DEFAULT_USER` | `default` | Username that owns every deck until accounts exist. Created on first use. |

The deck endpoints need Postgres with decksmith-db's schema, including `04-cards-board-key-commander-quantity.sql`.
The card endpoints work without a database.

## Endpoints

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

## Deck API

All decks belong to the single default user for now. Errors use the same JSON shape:
`400 invalid_request`, `404 not_found`, or `503 database_unavailable`.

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
- A deck card is `{scryfall_id, quantity, board}`. `quantity` defaults to 1 and must be at least 1;
  `board` defaults to `main` and is one of `commander`, `main`, `sideboard`, `considering`.
- The same card can be in several boards at once. The `commander` board is only allowed in
  commander decks. Repeats of a card and board in one request are added together.
- The deck API tests empty the `users`, `decks` and `cards` tables, so point `TEST_DATABASE_URL`
  at a throwaway database with the decksmith-db schema loaded.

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
