"""apppiles play [--json] [--log-dir DIR] [--offline --seed N]

Exit codes: 0 success, 1 reconciliation failed, 2 API or network error (argparse also uses 2
for usage errors, after printing the usage), 3 unexpected error (traceback on stderr).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import traceback
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from deckofcards import DeckError, DeckOfCardsClient

from .adapter import SdkDeckTable
from .engine import DeckTable, Event, EventHandler, GameError, Mode, play_game
from .fake import FakeDeckError, FakeDeckTable
from .ledger import Ledger
from .report import Report, fetch_api_piles, ledger_piles, reconcile

EXIT_OK, EXIT_RECONCILIATION_FAILED, EXIT_API_ERROR, EXIT_UNEXPECTED = 0, 1, 2, 3

GAME_ERRORS = (DeckError, GameError, FakeDeckError)

STEP_PROMPT = "Press Enter for the next card..."


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="apppiles", description="The Kings-start-a-pile card game.")
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser("play", help="play one game")
    play.add_argument("--json", action="store_true", help="print the final report as JSON")
    play.add_argument(
        "--log-dir", type=Path, default=Path("logs"), help="where ledger files go (default ./logs)"
    )
    play.add_argument(
        "--offline", action="store_true", help="use the in-memory deck instead of the live API"
    )
    play.add_argument("--seed", type=int, metavar="N", help="shuffle seed for --offline")
    play.add_argument("--step", action="store_true", help="wait for Enter after each discard")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.offline != (args.seed is not None):
        parser.error("--offline and --seed N must be used together")
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")

    try:
        if args.offline:
            return run_game(
                FakeDeckTable(seed=args.seed),
                mode="offline",
                log_dir=args.log_dir,
                json_output=args.json,
                step=args.step,
            )
        with DeckOfCardsClient() as client:
            return run_game(
                SdkDeckTable(client),
                mode="live",
                log_dir=args.log_dir,
                json_output=args.json,
                step=args.step,
            )
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return EXIT_UNEXPECTED


def run_game(
    table: DeckTable,
    *,
    mode: Mode,
    log_dir: Path,
    json_output: bool = False,
    out: TextIO | None = None,
    err: TextIO | None = None,
    game_id: str | None = None,
    step: bool = False,
    stdin: TextIO | None = None,
) -> int:
    """Play, log, report and reconcile one game. With ``json_output`` the event lines go to
    ``err`` so that ``out`` carries only the JSON report. With ``step`` it waits for a line
    on ``stdin`` after each discard."""
    out = out or sys.stdout
    console = (err or sys.stderr) if json_output else out
    game_id = game_id or uuid.uuid4().hex

    with Ledger(log_dir, game_id, console) as ledger:
        on_event: EventHandler = ledger.record
        if step:
            on_event = _pause_after_discards(ledger.record, console, stdin or sys.stdin)
        try:
            result = play_game(table, on_event, mode=mode, game_id=game_id)
        except GAME_ERRORS:
            report = Report.from_ledger(
                ledger_piles(ledger.events),
                note="Partial report from the ledger: the game stopped early.",
            )
            exit_code = EXIT_API_ERROR
        else:
            report, exit_code = _reconcile(table, result.deck_id, ledger)
        ledger.emit(
            "RECONCILIATION",
            status=report.status,
            mismatches=[m.to_json() for m in report.mismatches],
        )
        print(f"Ledger: {ledger.path}", file=console)

    if json_output:
        print(json.dumps(report.to_json(), indent=2), file=out)
    else:
        print(file=out)
        print(report.render(), file=out)
    return exit_code


def _pause_after_discards(record: EventHandler, console: TextIO, stdin: TextIO) -> EventHandler:
    """Wrap the ledger callback so it waits for Enter after each CARD_DISCARDED. If stdin is
    closed (EOF) it stops waiting rather than prompting for every remaining card."""
    waiting = True

    def on_event(event: Event) -> None:
        nonlocal waiting
        record(event)
        if waiting and event.event == "CARD_DISCARDED":
            print(STEP_PROMPT, end="", file=console, flush=True)
            if not stdin.readline():
                print(file=console)
                waiting = False

    return on_event


def _reconcile(table: DeckTable, deck_id: str, ledger: Ledger) -> tuple[Report, int]:
    piles = ledger_piles(ledger.events)
    try:
        api_piles = fetch_api_piles(table, deck_id, piles)
    except GAME_ERRORS as exc:
        ledger.emit(
            "ERROR",
            error_type=type(exc).__name__,
            message=str(exc),
            last_good_seq=ledger.last_seq,
        )
        note = "Report from the ledger: the piles could not be read back from the API."
        return Report.from_ledger(piles, note=note), EXIT_API_ERROR
    report = Report.from_api(api_piles, reconcile(piles, api_piles))
    return report, EXIT_RECONCILIATION_FAILED if report.mismatches else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
