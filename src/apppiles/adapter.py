"""The live ``DeckTable``: the game's four operations mapped onto the deckofcards SDK."""

from __future__ import annotations

from collections.abc import Sequence

from deckofcards import Card, Deck, DeckOfCardsClient, Pile

from .engine import DrawnCard, GameError


class SdkDeckTable:
    """Plays against the real API. ``cards`` swaps the shuffled 52-card deck for an
    unshuffled partial deck in that order (top card first), for predictable live tests."""

    def __init__(self, client: DeckOfCardsClient, cards: Sequence[str] | None = None) -> None:
        self.client = client
        self.cards = list(cards) if cards is not None else None

    def create_deck(self) -> Deck:
        if self.cards is not None:
            return self.client.new_partial_deck(self.cards, shuffle=False)
        return self.client.new_deck(shuffle=True, deck_count=1, jokers=False)

    def draw_one(self, deck_id: str) -> DrawnCard:
        result = self.client.draw(deck_id, count=1)
        if len(result.cards) != 1 or result.remaining is None:
            raise GameError(
                f"Expected one card and a remaining count, got {len(result.cards)} card(s) "
                f"and remaining={result.remaining}"
            )
        return DrawnCard(card=result.cards[0], remaining=result.remaining)

    def add_to_pile(self, deck_id: str, pile: str, card: Card) -> None:
        self.client.add_to_pile(deck_id, pile, [card])

    def list_pile(self, deck_id: str, pile: str) -> Pile:
        return self.client.list_pile(deck_id, pile)
