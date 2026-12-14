from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from apppiles import (
    STANDARD_DECK,
    DrawnCard,
    Event,
    FakeDeckError,
    FakeDeckTable,
    GameError,
    GameResult,
    play_game,
)
from deckofcards import Card, Deck

KINGS = ("KS", "KD", "KC", "KH")
NO_KINGS = [code for code in STANDARD_DECK if code not in KINGS]


def deck_order(*top: str, bottom: tuple[str, ...] = ()) -> list[str]:
    """A full 52-card order with the given cards first and last; the rest in new-deck order."""
    middle = [code for code in STANDARD_DECK if code not in top and code not in bottom]
    return [*top, *middle, *bottom]


def play(table: FakeDeckTable, **kwargs: Any) -> tuple[GameResult, list[Event]]:
    events: list[Event] = []
    kwargs.setdefault("mode", "offline")
    result = play_game(table, events.append, **kwargs)
    return result, events


def codes(cards: tuple[Card, ...]) -> list[str]:
    return [card.code for card in cards]


def piles_as_codes(result: GameResult) -> dict[str, list[str]]:
    return {name: codes(cards) for name, cards in result.piles.items()}


def of_type(events: list[Event], name: str) -> list[Event]:
    return [e for e in events if e.event == name]


def assert_event_stream_is_well_formed(events: list[Event]) -> None:
    """seq 1..n with no gaps, and events in the order a game produces them."""
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert len({e.game_id for e in events}) == 1
    names = [e.event for e in events]
    assert names[:2] == ["GAME_STARTED", "DECK_CREATED"]
    assert names[-1] == "GAME_COMPLETED"
    assert events[0].deck_id is None
    assert len({e.deck_id for e in events[1:]}) == 1

    turns = names[2:-1]
    i = 0
    while i < len(turns):
        assert turns[i] == "CARD_DRAWN", f"turn at event {i + 3} starts with {turns[i]}"
        i += 1
        if turns[i] == "PILE_STARTED":
            i += 1
        assert turns[i] == "CARD_DISCARDED", f"event {i + 3} is {turns[i]}"
        i += 1


def assert_rule_consequences(result: GameResult, events: list[Event], table: FakeDeckTable) -> None:
    """The "Rule consequences" from SPEC.md, for a full 52-card deck with four Kings."""
    piles = result.piles
    names = list(piles)

    # The table (standing in for the API) holds exactly what the engine recorded.
    for name in names:
        listed = table.list_pile(result.deck_id, name)
        assert listed.cards is not None
        assert codes(listed.cards) == codes(piles[name])

    # Total cards across all piles = 52, and the deck has 0 remaining.
    assert result.total_cards == 52
    assert sorted(c.code for cards in piles.values() for c in cards) == sorted(STANDARD_DECK)
    assert of_type(events, "CARD_DRAWN")[-1].data["deck_remaining"] == 0

    # Every King is the bottom card of some pile.
    bottoms = {cards[0].code for cards in piles.values()}
    assert set(KINGS) <= bottoms

    # Every pile except possibly pile-1 has a King as its bottom card.
    assert all(piles[name][0].is_king for name in names[1:])

    # Number of piles is 5, or 4 if the first card drawn is a King.
    first_card = of_type(events, "CARD_DRAWN")[0].data["card"]
    assert len(piles) == (4 if first_card.startswith("K") else 5)

    # No pile is ever empty: each pile gets its first card in the same turn it is started.
    assert all(cards for cards in piles.values())
    for i, event in enumerate(events):
        if event.event == "PILE_STARTED":
            nxt = events[i + 1]
            assert nxt.event == "CARD_DISCARDED"
            assert (nxt.data["pile"], nxt.data["pile_size"]) == (event.data["pile"], 1)

    # Pile names are sequential with no gaps: pile-1 ... pile-n.
    assert names == [f"pile-{n}" for n in range(1, len(names) + 1)]
    assert [e.data["pile"] for e in of_type(events, "PILE_STARTED")] == names


# Scenarios


def test_first_card_is_a_king() -> None:
    table = FakeDeckTable(deck_order("KH"))
    result, events = play(table)

    assert_rule_consequences(result, events, table)
    assert len(result.piles) == 4
    assert result.piles["pile-1"][0].code == "KH"
    started = of_type(events, "PILE_STARTED")
    assert [(e.data["pile"], e.data["reason"]) for e in started] == [
        ("pile-1", "first_card"),
        ("pile-2", "king"),
        ("pile-3", "king"),
        ("pile-4", "king"),
    ]


def test_two_kings_in_a_row() -> None:
    table = FakeDeckTable(deck_order("2C", "KH", "KS"))
    result, events = play(table)

    assert_rule_consequences(result, events, table)
    piles = piles_as_codes(result)
    assert piles["pile-1"] == ["2C"]
    assert piles["pile-2"] == ["KH"]  # the second King immediately starts the next pile
    assert piles["pile-3"][0] == "KS"


def test_two_kings_in_a_row_at_the_start() -> None:
    table = FakeDeckTable(deck_order("KH", "KS"))
    result, events = play(table)

    assert_rule_consequences(result, events, table)
    piles = piles_as_codes(result)
    assert piles["pile-1"] == ["KH"]
    assert piles["pile-2"][0] == "KS"
    assert len(piles) == 4


def test_king_as_the_last_card() -> None:
    table = FakeDeckTable(deck_order(bottom=("KH",)))
    result, events = play(table)

    assert_rule_consequences(result, events, table)
    assert list(result.piles)[-1] == "pile-5"
    assert codes(result.piles["pile-5"]) == ["KH"]
    assert [e.event for e in events[-4:]] == [
        "CARD_DRAWN",
        "PILE_STARTED",
        "CARD_DISCARDED",
        "GAME_COMPLETED",
    ]
    assert events[-1].data == {"total_piles": 5, "total_cards": 52}


def test_deck_with_no_kings_makes_one_pile() -> None:
    table = FakeDeckTable(NO_KINGS)
    result, events = play(table)

    assert_event_stream_is_well_formed(events)
    assert piles_as_codes(result) == {"pile-1": NO_KINGS}
    assert codes(table.list_pile(result.deck_id, "pile-1").cards or ()) == NO_KINGS
    assert [e.data["reason"] for e in of_type(events, "PILE_STARTED")] == ["first_card"]
    assert events[-1].data == {"total_piles": 1, "total_cards": 48}


@pytest.mark.parametrize("seed", range(100))
def test_seeded_random_games_satisfy_rule_consequences(seed: int) -> None:
    table = FakeDeckTable(seed=seed)
    result, events = play(table)
    assert_event_stream_is_well_formed(events)
    assert_rule_consequences(result, events, table)


def test_seeded_games_cover_both_pile_counts() -> None:
    first_is_king = [FakeDeckTable(seed=s).order[0].startswith("K") for s in range(100)]
    assert any(first_is_king) and not all(first_is_king)


# Events


def test_events_for_a_small_game_in_order() -> None:
    start = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    ticks = iter(start + timedelta(seconds=n) for n in range(100))
    table = FakeDeckTable(["2C", "KH", "3D"], deck_id="deck-1")
    _, events = play(table, game_id="game-1", clock=lambda: next(ticks))

    assert [(e.seq, e.event, e.deck_id, e.data) for e in events] == [
        (1, "GAME_STARTED", None, {"mode": "offline"}),
        (2, "DECK_CREATED", "deck-1", {"remaining": 3, "shuffled": False}),
        (3, "CARD_DRAWN", "deck-1", {"card": "2C", "deck_remaining": 2}),
        (4, "PILE_STARTED", "deck-1", {"pile": "pile-1", "reason": "first_card"}),
        (5, "CARD_DISCARDED", "deck-1", {"card": "2C", "pile": "pile-1", "pile_size": 1, "face_down": True}),
        (6, "CARD_DRAWN", "deck-1", {"card": "KH", "deck_remaining": 1}),
        (7, "PILE_STARTED", "deck-1", {"pile": "pile-2", "reason": "king"}),
        (8, "CARD_DISCARDED", "deck-1", {"card": "KH", "pile": "pile-2", "pile_size": 1, "face_down": True}),
        (9, "CARD_DRAWN", "deck-1", {"card": "3D", "deck_remaining": 0}),
        (10, "CARD_DISCARDED", "deck-1", {"card": "3D", "pile": "pile-2", "pile_size": 2, "face_down": True}),
        (11, "GAME_COMPLETED", "deck-1", {"total_piles": 2, "total_cards": 3}),
    ]
    assert {e.game_id for e in events} == {"game-1"}
    assert [e.ts for e in events[:2]] == ["2026-12-13T18:00:00+00:00", "2026-12-13T18:00:01+00:00"]


def test_default_timestamps_are_utc_iso8601_and_game_id_is_generated() -> None:
    _, events = play(FakeDeckTable(["2C"]), mode="live")
    assert events[0].data == {"mode": "live"}
    assert all(datetime.fromisoformat(e.ts).utcoffset() == timedelta(0) for e in events)
    assert events[0].game_id


def test_one_call_per_draw_and_one_per_discard() -> None:
    table = FakeDeckTable(seed=7)
    play(table)
    assert Counter(table.calls) == {"create_deck": 1, "draw_one": 52, "add_to_pile": 52}


# Errors


class FailingTable(FakeDeckTable):
    """Raises on the nth call to the named method."""

    def __init__(self, cards: list[str], method: str, nth: int) -> None:
        super().__init__(cards)
        self.fail_method, self.fail_at, self.seen = method, nth, 0

    def _maybe_fail(self, method: str) -> None:
        if method == self.fail_method:
            self.seen += 1
            if self.seen == self.fail_at:
                raise ConnectionError(f"{method} timed out")

    def create_deck(self) -> Deck:
        self._maybe_fail("create_deck")
        return super().create_deck()

    def draw_one(self, deck_id: str) -> DrawnCard:
        self._maybe_fail("draw_one")
        return super().draw_one(deck_id)

    def add_to_pile(self, deck_id: str, pile: str, card: Card) -> None:
        self._maybe_fail("add_to_pile")
        super().add_to_pile(deck_id, pile, card)


@pytest.mark.parametrize(
    ("method", "nth", "last_good_event"),
    [("create_deck", 1, "GAME_STARTED"), ("draw_one", 2, "CARD_DISCARDED"), ("add_to_pile", 2, "CARD_DRAWN")],
)
def test_failure_reports_error_and_stops_without_retrying(
    method: str, nth: int, last_good_event: str
) -> None:
    table = FailingTable(["2C", "KH", "3D"], method, nth)
    events: list[Event] = []
    with pytest.raises(ConnectionError):
        play_game(table, events.append, mode="offline")

    error = events[-1]
    assert error.event == "ERROR"
    assert error.data == {
        "error_type": "ConnectionError",
        "message": f"{method} timed out",
        "last_good_seq": error.seq - 1,
    }
    assert events[-2].event == last_good_event
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert table.calls.count(method) == nth - 1  # the failed call was not retried


def test_deck_that_miscounts_remaining_stops_the_game() -> None:
    class Miscounting(FakeDeckTable):
        def draw_one(self, deck_id: str) -> DrawnCard:
            drawn = super().draw_one(deck_id)
            return drawn._replace(remaining=drawn.remaining + 1)

    events: list[Event] = []
    with pytest.raises(GameError):
        play_game(Miscounting(["2C", "3C"]), events.append, mode="offline")
    assert [e.event for e in events[-2:]] == ["CARD_DRAWN", "ERROR"]
    assert events[-1].data["error_type"] == "GameError"


# Fake deck


def test_fake_seeded_shuffle_is_repeatable_and_seed_dependent() -> None:
    assert FakeDeckTable(seed=42).order == FakeDeckTable(seed=42).order
    assert FakeDeckTable(seed=42).order != FakeDeckTable(seed=43).order
    assert sorted(FakeDeckTable(seed=42).order) == sorted(STANDARD_DECK)


def test_fake_deck_ids_and_shuffled_flag() -> None:
    seeded = FakeDeckTable(seed=5).create_deck()
    assert seeded == Deck(deck_id="offline-5", remaining=52, shuffled=True)
    fixed = FakeDeckTable(["2C", "3C"]).create_deck()
    assert fixed == Deck(deck_id="offline-fixed", remaining=2, shuffled=False)


def test_fake_draws_from_the_top_and_lists_piles_bottom_to_top() -> None:
    table = FakeDeckTable(["KH", "0S", "AD"])
    deck_id = table.create_deck().deck_id
    drawn = [table.draw_one(deck_id) for _ in range(3)]
    assert [(d.card.code, d.remaining) for d in drawn] == [("KH", 2), ("0S", 1), ("AD", 0)]
    assert drawn[1].card.rank == "10"
    for d in drawn:
        table.add_to_pile(deck_id, "p", d.card)
    pile = table.list_pile(deck_id, "p")
    assert pile.remaining == 3
    assert pile.bottom is not None and pile.bottom.code == "KH"
    assert pile.top is not None and pile.top.code == "AD"


def test_fake_rejects_what_the_api_would_reject() -> None:
    table = FakeDeckTable(["2C"])
    with pytest.raises(FakeDeckError, match="Deck ID does not exist"):
        table.draw_one("offline-fixed")  # deck not created yet
    deck_id = table.create_deck().deck_id
    undrawn = Card(code="2C", rank="2", suit="CLUBS", image="")
    with pytest.raises(FakeDeckError, match="has not been drawn"):
        table.add_to_pile(deck_id, "p", undrawn)
    with pytest.raises(FakeDeckError, match="Deck ID does not exist"):
        table.draw_one("other-deck")
    table.draw_one(deck_id)
    with pytest.raises(FakeDeckError, match="Not enough cards"):
        table.draw_one(deck_id)
    with pytest.raises(FakeDeckError, match="does not exist"):
        table.list_pile(deck_id, "never-started")


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"cards": ["2C"], "seed": 1}, {"cards": ["2C", "2C"]}, {"cards": ["10S"]}, {"cards": ["X1"]}],
    ids=["neither", "both", "duplicate", "bad-code", "joker"],
)
def test_fake_rejects_bad_setup(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        FakeDeckTable(**kwargs)
