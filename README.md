# Decksmith Backend

Flask API that wraps the [Scryfall API](https://scryfall.com/docs/api) for the Decksmith frontend.

## Running

```bash
uv run decksmith-backend --env dev    # Flask dev server with reload
uv run decksmith-backend --env prod   # waitress
uv run pytest                         # offline tests (Scryfall is stubbed)
```

The Docker image starts the prod server on port 8080.

| Env var | Default | Purpose |
| --- | --- | --- |
| `DECKSMITH_HOST` | `0.0.0.0` | Bind address |
| `DECKSMITH_PORT` | `8080` | Port |
| `DECKSMITH_CORS_ORIGINS` | `*` | Comma-separated origins allowed to call `/api/*` |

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
