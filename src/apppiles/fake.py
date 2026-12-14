"""In-memory ``DeckTable`` for tests and the offline demo. It follows the live API's rules:
the first card in the order is the top of the deck, piles list bottom -> top, and only
drawn cards can be placed on a pile."""

from __future__ import annotations

import random
from collections.abc import Sequence

from deckofcards import Card, Deck, Pile

from .engine import DrawnCard

# The API's new-deck order: spades, diamonds, clubs, hearts; ace to king; 0 is the ten.
STANDARD_DECK: tuple[str, ...] = tuple(rank + suit for suit in "SDCH" for rank in "A234567890JQK")


class FakeDeckError(Exception):
    """The fake was used in a way the real API would reject."""


class FakeDeckTable:
    """Give either ``cards`` (a fixed order, top card first) or ``seed`` (a shuffled 52-card deck)."""

    def __init__(
        self,
        cards: Sequence[str] | None = None,
        *,
        seed: int | None = None,
        deck_id: str | None = None,
    ) -> None:
        if (cards is None) == (seed is None):
            raise ValueError("Give exactly one of cards or seed")
        if cards is not None:
            order = [code.upper() for code in cards]
            unknown = [code for code in order if code not in STANDARD_DECK]
            if unknown:
                raise ValueError(f"Not standard card codes: {', '.join(unknown)}")
            if len(set(order)) != len(order):
                raise ValueError("A deck cannot contain the same card twice")
        else:
            order = list(STANDARD_DECK)
            random.Random(seed).shuffle(order)
        self.order: tuple[str, ...] = tuple(order)
        self.shuffled = seed is not None
        self.deck_id = deck_id or (f"offline-{seed}" if seed is not None else "offline-fixed")
        self.calls: list[str] = []
        self._created = False
        self._deck: list[str] = []
        self._in_hand: set[str] = set()
        self._piles: dict[str, list[str]] = {}

    def create_deck(self) -> Deck:
        self.calls.append("create_deck")
        self._created = True
        self._deck = list(self.order)
        self._in_hand.clear()
        self._piles.clear()
        return Deck(deck_id=self.deck_id, remaining=len(self._deck), shuffled=self.shuffled)

    def draw_one(self, deck_id: str) -> DrawnCard:
        self.calls.append("draw_one")
        self._check_deck(deck_id)
        if not self._deck:
            raise FakeDeckError("Not enough cards remaining to draw 1 additional")
        code = self._deck.pop(0)
        self._in_hand.add(code)
        return DrawnCard(card=_card(code), remaining=len(self._deck))

    def add_to_pile(self, deck_id: str, pile: str, card: Card) -> None:
        self.calls.append("add_to_pile")
        self._check_deck(deck_id)
        if not pile.strip():
            raise FakeDeckError("Pile name must not be empty")
        if card.code in self._in_hand:
            self._in_hand.remove(card.code)
        else:
            source = next((p for p in self._piles.values() if card.code in p), None)
            if source is None:
                raise FakeDeckError(f"{card.code} has not been drawn from this deck")
            source.remove(card.code)
        self._piles.setdefault(pile, []).append(card.code)

    def list_pile(self, deck_id: str, pile: str) -> Pile:
        self.calls.append("list_pile")
        self._check_deck(deck_id)
        if pile not in self._piles:
            raise FakeDeckError(f"Pile {pile!r} does not exist")
        cards = tuple(_card(code) for code in self._piles[pile])
        return Pile(name=pile, remaining=len(cards), cards=cards)

    def _check_deck(self, deck_id: str) -> None:
        if not self._created or deck_id != self.deck_id:
            raise FakeDeckError("Deck ID does not exist.")


def _card(code: str) -> Card:
    return Card.from_api({"code": code, "image": ""})
