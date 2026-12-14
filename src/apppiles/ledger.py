"""The transaction log: one JSON object per line in logs/game-<game_id>.jsonl, echoed to the console."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

from .engine import Event


class Ledger:
    """Append-only event log. ``record`` is the engine's event callback; ``emit`` adds the
    app's own events (RECONCILIATION, report-time ERROR) with the next seq."""

    def __init__(self, log_dir: Path, game_id: str, console: TextIO | None = None) -> None:
        self.game_id = game_id
        self.console = console
        self.events: list[Event] = []
        log_dir.mkdir(parents=True, exist_ok=True)
        self.path = log_dir / f"game-{game_id}.jsonl"
        self._file = self.path.open("x", encoding="utf-8")

    @property
    def last_seq(self) -> int:
        return self.events[-1].seq if self.events else 0

    def record(self, event: Event) -> None:
        if event.seq != self.last_seq + 1:
            raise ValueError(f"Ledger expected seq {self.last_seq + 1}, got {event.seq}")
        if event.game_id != self.game_id:
            raise ValueError(f"Event for game {event.game_id} sent to the ledger of {self.game_id}")
        self._file.write(json.dumps(to_json(event), ensure_ascii=False) + "\n")
        self._file.flush()
        self.events.append(event)
        if self.console is not None:
            print(format_event(event), file=self.console, flush=True)

    def emit(self, name: str, **data: Any) -> Event:
        event = Event(
            seq=self.last_seq + 1,
            ts=datetime.now(UTC).isoformat(),
            game_id=self.game_id,
            deck_id=self.events[-1].deck_id if self.events else None,
            event=name,
            data=data,
        )
        self.record(event)
        return event

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> Ledger:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def to_json(event: Event) -> dict[str, Any]:
    return {
        "seq": event.seq,
        "ts": event.ts,
        "game_id": event.game_id,
        "deck_id": event.deck_id,
        "event": event.event,
        **event.data,
    }


def format_event(event: Event) -> str:
    d = event.data
    prefix = f"#{event.seq:03d}"
    match event.event:
        case "GAME_STARTED":
            return f"{prefix} GAME {event.game_id} started ({d['mode']})"
        case "DECK_CREATED":
            shuffled = {True: "shuffled", False: "not shuffled"}.get(d["shuffled"], "shuffle unknown")
            return f"{prefix} DECK {event.deck_id} created ({d['remaining']} cards, {shuffled})"
        case "CARD_DRAWN":
            return f"{prefix} DRAWN {d['card']} (deck: {d['deck_remaining']} left)"
        case "PILE_STARTED":
            return f"{prefix} PILE {d['pile']} started ({d['reason'].replace('_', ' ')})"
        case "CARD_DISCARDED":
            size = d["pile_size"]
            return (
                f"{prefix} DISCARDED {d['card']} → {d['pile']} [face down] "
                f"({d['pile']}: {size} card{'' if size == 1 else 's'})"
            )
        case "GAME_COMPLETED":
            return f"{prefix} COMPLETED {d['total_piles']} piles, {d['total_cards']} cards"
        case "RECONCILIATION":
            count = len(d["mismatches"])
            detail = f" ({count} mismatch{'' if count == 1 else 'es'})" if count else ""
            return f"{prefix} RECONCILIATION {d['status'].replace('_', ' ')}{detail}"
        case "ERROR":
            return (
                f"{prefix} ERROR {d['error_type']}: {d['message']} "
                f"(last good: #{d['last_good_seq']:03d})"
            )
        case _:
            return f"{prefix} {event.event} {json.dumps(d)}"
