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
| `SCRYFALL_API_URL` | `https://api.scryfall.com` | Scryfall API used by deck auto-tagging |
| `DECKSMITH_DEFAULT_USER` | `default` | Username that owns every deck until accounts exist. Created on first use. |

The deck endpoints need Postgres with decksmith-db's schema, including `04-cards-board-key-commander-quantity.sql`
and `06-deck-tags.sql`.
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
`400 invalid_request`, `404 not_found` (no such deck, card or tag), `502 scryfall_unavailable`
(auto-tag only), or `503 database_unavailable`.

| Method   | Path                                      | Body                                                   | Returns |
|----------|-------------------------------------------|--------------------------------------------------------|---------|
| `GET`    | `/api/decks`                              |                                                        | Deck summaries with `card_count` (commander + main) |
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
- A deck card is `{scryfall_id, quantity, board}`. `quantity` defaults to 1 and must be at least 1;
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

- The deck API tests empty the `users`, `decks`, `cards`, `deck_tags` and `card_tags`
  tables, so point `TEST_DATABASE_URL`
  at a throwaway database with the decksmith-db schema loaded.
