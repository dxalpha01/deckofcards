"""The piles game: draw every card one by one, starting a new pile at each King.

The engine never talks to the network or prints. It plays against a ``DeckTable``
(the live SDK behind an adapter, or ``FakeDeckTable``) and reports every ledger
event through a callback.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, NamedTuple, Protocol, TypeVar

from deckofcards import Card, Deck, Pile

Mode = Literal["live", "offline"]
T = TypeVar("T")


class DrawnCard(NamedTuple):
    card: Card
    remaining: int


class DeckTable(Protocol):
    """Everything the game needs from a deck of cards."""

    def create_deck(self) -> Deck:
        """Create a new shuffled 52-card deck without jokers."""
        ...

    def draw_one(self, deck_id: str) -> DrawnCard:
        """Draw the top card and report how many cards are left in the deck."""
        ...

    def add_to_pile(self, deck_id: str, pile: str, card: Card) -> None:
        """Place one drawn card on top of a pile, creating the pile if needed."""
        ...

    def list_pile(self, deck_id: str, pile: str) -> Pile:
        """The cards in a pile, ordered bottom -> top."""
        ...


@dataclass(frozen=True, slots=True)
class Event:
    """One ledger entry. ``data`` holds the event-specific fields from the spec."""

    seq: int
    ts: str
    game_id: str
    deck_id: str | None
    event: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GameResult:
    game_id: str
    deck_id: str
    piles: dict[str, tuple[Card, ...]]
    """Pile name -> cards ordered bottom -> top, in the order the piles were started."""

    @property
    def total_cards(self) -> int:
        return sum(len(cards) for cards in self.piles.values())


class GameError(Exception):
    """The deck behaved in a way that makes the game impossible to continue."""


EventHandler = Callable[[Event], None]
Clock = Callable[[], datetime]


def play_game(
    table: DeckTable,
    on_event: EventHandler,
    *,
    mode: Mode,
    game_id: str | None = None,
    clock: Clock | None = None,
) -> GameResult:
    """Play one full game.

    If the table raises, an ERROR event is reported and the exception propagates;
    there are no retries, because a repeated draw or discard could lose a card.
    """
    return _Game(table, on_event, mode, game_id or uuid.uuid4().hex, clock or _utc_now).play()


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _Game:
    def __init__(
        self, table: DeckTable, on_event: EventHandler, mode: Mode, game_id: str, clock: Clock
    ) -> None:
        self.table = table
        self.on_event = on_event
        self.mode = mode
        self.game_id = game_id
        self.clock = clock
        self.seq = 0
        self.deck_id: str | None = None
        self.piles: dict[str, list[Card]] = {}

    def play(self) -> GameResult:
        self.emit("GAME_STARTED", mode=self.mode)
        deck = self.guard(self.table.create_deck)
        self.deck_id = deck.deck_id
        self.emit("DECK_CREATED", remaining=deck.remaining, shuffled=deck.shuffled)

        remaining = deck.remaining
        while remaining > 0:
            remaining = self.turn(deck.deck_id, remaining)

        piles = {name: tuple(cards) for name, cards in self.piles.items()}
        result = GameResult(game_id=self.game_id, deck_id=deck.deck_id, piles=piles)
        self.emit("GAME_COMPLETED", total_piles=len(piles), total_cards=result.total_cards)
        return result

    def turn(self, deck_id: str, remaining: int) -> int:
        drawn = self.guard(lambda: self.table.draw_one(deck_id))
        card = drawn.card
        self.emit("CARD_DRAWN", card=card.code, deck_remaining=drawn.remaining)
        if drawn.remaining != remaining - 1:
            error = GameError(
                f"Deck reported {drawn.remaining} cards remaining after drawing {card.code}, "
                f"expected {remaining - 1}"
            )
            self.report_error(error)
            raise error

        if not self.piles:
            pile, reason = "pile-1", "first_card"
        elif card.is_king:
            pile, reason = f"pile-{len(self.piles) + 1}", "king"
        else:
            pile, reason = f"pile-{len(self.piles)}", None

        self.guard(lambda: self.table.add_to_pile(deck_id, pile, card))
        if reason is not None:
            self.piles[pile] = []
            self.emit("PILE_STARTED", pile=pile, reason=reason)
        self.piles[pile].append(card)
        self.emit(
            "CARD_DISCARDED",
            card=card.code,
            pile=pile,
            pile_size=len(self.piles[pile]),
            face_down=True,
        )
        return drawn.remaining

    def guard(self, action: Callable[[], T]) -> T:
        try:
            return action()
        except Exception as exc:
            self.report_error(exc)
            raise

    def report_error(self, exc: Exception) -> None:
        self.emit(
            "ERROR", error_type=type(exc).__name__, message=str(exc), last_good_seq=self.seq
        )

    def emit(self, event: str, **data: Any) -> None:
        self.seq += 1
        self.on_event(
            Event(
                seq=self.seq,
                ts=self.clock().isoformat(),
                game_id=self.game_id,
                deck_id=self.deck_id,
                event=event,
                data=data,
            )
        )
