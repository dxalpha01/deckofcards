from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_SUITS_BY_LETTER = {"S": "SPADES", "D": "DIAMONDS", "C": "CLUBS", "H": "HEARTS"}


@dataclass(frozen=True, slots=True)
class Card:
    code: str
    rank: str
    suit: str
    image: str

    @property
    def is_king(self) -> bool:
        return self.code.startswith("K")

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Card:
        code = str(data["code"]).upper()
        if code.startswith("X"):
            rank = str(data.get("value", "JOKER"))
            suit = str(data.get("suit", ""))
        else:
            rank = "10" if code[0] == "0" else code[0]
            suit = str(data.get("suit") or _SUITS_BY_LETTER[code[-1]])
        return cls(code=code, rank=rank, suit=suit, image=str(data["image"]))


@dataclass(frozen=True, slots=True)
class Deck:
    """``shuffled`` is ``None`` when the response doesn't include it (e.g. return_cards)."""

    deck_id: str
    remaining: int
    shuffled: bool | None = None


@dataclass(frozen=True, slots=True)
class Pile:
    """A pile; ``cards`` is ordered bottom -> top and is ``None`` when the endpoint doesn't list them."""

    name: str
    remaining: int
    cards: tuple[Card, ...] | None = None

    @property
    def top(self) -> Card | None:
        return self.cards[-1] if self.cards else None

    @property
    def bottom(self) -> Card | None:
        return self.cards[0] if self.cards else None


@dataclass(frozen=True, slots=True)
class DrawResult:
    deck_id: str
    cards: tuple[Card, ...]
    remaining: int | None = None
