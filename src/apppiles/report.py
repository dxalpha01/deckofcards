"""End-of-game report and reconciliation of the ledger against the API's piles."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from deckofcards import Pile

from .engine import DeckTable, Event

Status = Literal["passed", "failed", "not_run"]

_RANKS = {"A": "Ace", "0": "10", "J": "Jack", "Q": "Queen", "K": "King"}
_SUITS = {"S": "Spades", "D": "Diamonds", "C": "Clubs", "H": "Hearts"}


def describe(code: str | None) -> str:
    """'KH' -> 'King of Hearts', '0S' -> '10 of Spades'."""
    if not code:
        return "-"
    return f"{_RANKS.get(code[0], code[0])} of {_SUITS.get(code[1], code[1])}"


def ledger_piles(events: Iterable[Event]) -> dict[str, list[str]]:
    """Replay CARD_DISCARDED events: pile name -> card codes bottom -> top, in start order."""
    piles: dict[str, list[str]] = {}
    for event in events:
        if event.event == "CARD_DISCARDED":
            piles.setdefault(event.data["pile"], []).append(event.data["card"])
    return piles


def fetch_api_piles(table: DeckTable, deck_id: str, names: Iterable[str]) -> dict[str, Pile]:
    return {name: table.list_pile(deck_id, name) for name in names}


@dataclass(frozen=True, slots=True)
class Mismatch:
    pile: str
    field: Literal["count", "bottom", "top"]
    ledger: int | str | None
    api: int | str | None

    def to_json(self) -> dict[str, Any]:
        return {"pile": self.pile, "field": self.field, "ledger": self.ledger, "api": self.api}

    def describe(self) -> str:
        if self.field == "count":
            return f"{self.pile} count: ledger {self.ledger}, API {self.api}"
        ledger, api = (describe(v if isinstance(v, str) else None) for v in (self.ledger, self.api))
        return f"{self.pile} {self.field}: ledger {ledger}, API {api}"


def reconcile(ledger: Mapping[str, list[str]], api: Mapping[str, Pile]) -> tuple[Mismatch, ...]:
    """Compare each pile's count, bottom card and top card between the ledger and the API."""
    mismatches: list[Mismatch] = []
    for name, codes in ledger.items():
        pile = api[name]
        checks: list[tuple[Literal["count", "bottom", "top"], int | str | None, int | str | None]] = [
            ("count", len(codes), pile.remaining),
            ("bottom", codes[0] if codes else None, pile.bottom.code if pile.bottom else None),
            ("top", codes[-1] if codes else None, pile.top.code if pile.top else None),
        ]
        mismatches += [Mismatch(name, f, want, got) for f, want, got in checks if want != got]
    return tuple(mismatches)


@dataclass(frozen=True, slots=True)
class PileRow:
    name: str
    count: int
    bottom: str | None
    top: str | None


@dataclass(frozen=True, slots=True)
class Report:
    piles: tuple[PileRow, ...]
    status: Status
    mismatches: tuple[Mismatch, ...] = ()
    note: str | None = None

    @property
    def total_cards(self) -> int:
        return sum(row.count for row in self.piles)

    @property
    def total_piles(self) -> int:
        return len(self.piles)

    @classmethod
    def from_ledger(cls, ledger: Mapping[str, list[str]], note: str) -> Report:
        rows = tuple(
            PileRow(name, len(codes), codes[0] if codes else None, codes[-1] if codes else None)
            for name, codes in ledger.items()
        )
        return cls(piles=rows, status="not_run", note=note)

    @classmethod
    def from_api(
        cls, api: Mapping[str, Pile], mismatches: tuple[Mismatch, ...]
    ) -> Report:
        rows = tuple(
            PileRow(
                name,
                pile.remaining,
                pile.bottom.code if pile.bottom else None,
                pile.top.code if pile.top else None,
            )
            for name, pile in api.items()
        )
        return cls(piles=rows, status="failed" if mismatches else "passed", mismatches=mismatches)

    def to_json(self) -> dict[str, Any]:
        return {
            "piles": [
                {"name": r.name, "count": r.count, "bottom": r.bottom, "top": r.top}
                for r in self.piles
            ],
            "total_cards": self.total_cards,
            "total_piles": self.total_piles,
            "reconciliation": {
                "status": self.status,
                "mismatches": [m.to_json() for m in self.mismatches],
            },
        }

    def render(self) -> str:
        table = [("Pile", "Cards", "Bottom", "Top")] + [
            (r.name, str(r.count), describe(r.bottom), describe(r.top)) for r in self.piles
        ]
        widths = [max(len(row[i]) for row in table) for i in range(4)]
        lines = [self.note] if self.note else []
        lines += [
            f"{name:<{widths[0]}}  {cards:>{widths[1]}}  {bottom:<{widths[2]}}  {top}".rstrip()
            for name, cards, bottom, top in table
        ]
        status = self.status.replace("_", " ").upper()
        lines.append(f"Total {self.total_cards}  Piles: {self.total_piles}  Reconciliation: {status}")
        if self.mismatches:
            lines.append("Mismatches:")
            lines += [f"  {m.describe()}" for m in self.mismatches]
        return "\n".join(lines)
