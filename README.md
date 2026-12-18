# Decksmith Backend

## Commander brackets and combos

Bracket rules follow the [December 14, 2026 Commander Brackets update](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026).

| Endpoint | Description |
|----------|-------------|
| `GET /api/gamechangers` | The Commander Game Changer list from Scryfall (`is:gamechanger`), with each card's category. Cached for 24 hours; `?refresh=true` refetches. |
| `POST /api/deck/combos` | Combos in the deck from [Commander Spellbook](https://backend.commanderspellbook.com/), with two-card infinite combos listed separately. |
| `POST /api/deck/bracket` | The deck's bracket (1–5), the reasons it can't go lower, its Game Changers, two-card combos, mass land denial and extra turn cards. |

Both `POST` endpoints take the deck as JSON. A card is a name, or an object with a `name` or a `scryfall_id` and an optional `quantity`:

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

## Tests

```bash
uv run pytest
```
