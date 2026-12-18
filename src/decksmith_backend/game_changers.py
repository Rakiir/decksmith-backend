"""Commander Game Changers, fetched from Scryfall.

Scryfall flags every card on the official Game Changer list with
``game_changer: true`` and exposes them through the ``is:gamechanger`` search,
so the list itself always comes from Scryfall. Scryfall does not publish the
categories Wizards added in the December 14, 2026 bracket update, so those are
kept here. Only the "Permanent Fast Mana" category changes a deck's bracket.

Source: https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026
"""

import threading
import time
from dataclasses import dataclass

import scrython

GAME_CHANGER_QUERY = "is:gamechanger"
CACHE_TTL_SECONDS = 24 * 60 * 60

DISRUPTION = "Disruption"
TUTORS = "Tutors"
RESOURCE_ADVANTAGE = "Resource Advantage"
PERMANENT_FAST_MANA = "Permanent Fast Mana"
COMBO_PIECES = "Combo Pieces"

GAME_CHANGER_CATEGORIES: dict[str, list[str]] = {
    DISRUPTION: [
        "Aura Shards",
        "Braids, Cabal Minion",
        "Cyclonic Rift",
        "Drannith Magistrate",
        "Farewell",
        "Fierce Guardianship",
        "Force of Will",
        "Glacial Chasm",
        "Grand Arbiter Augustin IV",
        "Humility",
        "Narset, Parter of Veils",
        "Notion Thief",
        "Opposition Agent",
        "Orcish Bowmasters",
        "Teferi's Protection",
        "Tergrid, God of Fright",
        "The Tabernacle at Pendrell Vale",
    ],
    TUTORS: [
        "Crop Rotation",
        "Demonic Consultation",
        "Demonic Tutor",
        "Enlightened Tutor",
        "Entomb",
        "Gamble",
        "Gifts Ungiven",
        "Imperial Seal",
        "Intuition",
        "Mystical Tutor",
        "Natural Order",
        "Survival of the Fittest",
        "Tainted Pact",
        "Vampiric Tutor",
        "Worldly Tutor",
    ],
    RESOURCE_ADVANTAGE: [
        "Bolas's Citadel",
        "Field of the Dead",
        "Griselbrand",
        "Jeska's Will",
        "Mana Drain",
        "Necropotence",
        "Rhystic Study",
        "Seedborn Muse",
        "Smothering Tithe",
        "Sylvan Primordial",
        "The One Ring",
    ],
    PERMANENT_FAST_MANA: [
        "Ancient Tomb",
        "Chrome Mox",
        "Gaea's Cradle",
        "Gemstone Caverns",
        "Grim Monolith",
        "Lion's Eye Diamond",
        "Mana Vault",
        "Mishra's Workshop",
        "Mox Amber",
        "Mox Diamond",
        "Mox Opal",
        "Serra's Sanctum",
    ],
    COMBO_PIECES: [
        "Ad Nauseam",
        "Displacer Kitten",
        "Thassa's Oracle",
        "Underworld Breach",
    ],
}


def normalize_name(name: str) -> str:
    """Lower-cased, trimmed card name used for matching."""
    return " ".join(name.strip().lower().split())


def name_keys(name: str) -> set[str]:
    """Keys a card name can be matched under: the full name and, for
    double-faced or split cards, each face name."""
    keys = {normalize_name(name)}
    if "//" in name:
        keys.update(normalize_name(face) for face in name.split("//") if face.strip())
    return keys


_CATEGORY_BY_NAME: dict[str, str] = {
    normalize_name(card): category
    for category, cards in GAME_CHANGER_CATEGORIES.items()
    for card in cards
}


def category_for(name: str) -> str | None:
    for key in name_keys(name):
        if key in _CATEGORY_BY_NAME:
            return _CATEGORY_BY_NAME[key]
    return None


@dataclass(frozen=True)
class GameChanger:
    name: str
    scryfall_id: str | None
    oracle_id: str | None
    category: str | None

    @property
    def is_fast_mana(self) -> bool:
        return self.category == PERMANENT_FAST_MANA

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "scryfall_id": self.scryfall_id,
            "oracle_id": self.oracle_id,
            "category": self.category,
            "fast_mana": self.is_fast_mana,
        }


def fetch_game_changers_from_scryfall() -> list[GameChanger]:
    """Every card on the Game Changer list, straight from Scryfall."""
    search = scrython.cards.Search(q=GAME_CHANGER_QUERY, order="name")
    game_changers = []
    for card in search.iter_all():
        data = card if isinstance(card, dict) else card.to_dict()
        # Defensive: only keep cards Scryfall itself flags
        if data.get("game_changer") is False:
            continue
        name = data["name"]
        game_changers.append(GameChanger(
            name=name,
            scryfall_id=data.get("id"),
            oracle_id=data.get("oracle_id"),
            category=category_for(name),
        ))
    return game_changers


class GameChangerList:
    """Thread-safe, time-cached copy of the Game Changer list."""

    def __init__(self, fetcher=fetch_game_changers_from_scryfall, ttl_seconds: int = CACHE_TTL_SECONDS):
        self._fetcher = fetcher
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._cards: list[GameChanger] | None = None
        self._by_key: dict[str, GameChanger] = {}
        self._fetched_at = 0.0

    def all(self, force_refresh: bool = False) -> list[GameChanger]:
        with self._lock:
            expired = time.monotonic() - self._fetched_at > self._ttl
            if self._cards is None or expired or force_refresh:
                try:
                    cards = self._fetcher()
                except Exception:
                    # Keep serving a stale list rather than failing outright
                    if self._cards is None:
                        raise
                    print("Game Changer refresh from Scryfall failed; serving cached list.")
                else:
                    self._cards = cards
                    self._by_key = {key: gc for gc in cards for key in name_keys(gc.name)}
                    self._fetched_at = time.monotonic()
            return list(self._cards)

    def lookup(self, name: str) -> GameChanger | None:
        self.all()
        for key in name_keys(name):
            if key in self._by_key:
                return self._by_key[key]
        return None


game_changers = GameChangerList()
