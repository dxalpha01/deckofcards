from __future__ import annotations

import io
import json
from collections import Counter
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import httpx
import pytest

from apppiles import STANDARD_DECK, Event, FakeDeckError, FakeDeckTable
from apppiles.adapter import SdkDeckTable
from apppiles.cli import main, run_game
from apppiles.engine import GameError
from apppiles.ledger import Ledger, format_event
from apppiles.report import Mismatch, Report, describe, reconcile
from deckofcards import Card, DeckOfCardsClient, Pile

Reply = httpx.Response | Exception


def read_ledger(log_dir: Path) -> list[dict[str, Any]]:
    (path,) = log_dir.glob("game-*.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def pile(name: str, *codes: str) -> Pile:
    cards = tuple(Card.from_api({"code": c, "image": ""}) for c in codes)
    return Pile(name=name, remaining=len(cards), cards=cards)


def run(table: Any, tmp_path: Path, mode: Any = "offline", json_output: bool = True) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = run_game(table, mode=mode, log_dir=tmp_path, json_output=json_output, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class FakeHttpApi:
    """An httpx MockTransport handler that serves the four endpoints the game uses, backed by a
    FakeDeckTable, so the real adapter and SDK are exercised. ``fail_on=(action, n, reply)``
    replaces the nth call of an action ("new", "draw", "add", "list") with ``reply``."""

    def __init__(self, cards: list[str], fail_on: tuple[str, int, Reply] | None = None) -> None:
        self.table = FakeDeckTable(cards, deck_id="httpdeck")
        self.fail_on = fail_on
        self.counts: Counter[str] = Counter()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.removeprefix("/api/").strip("/").split("/")
        action = "new" if parts[1] == "new" else parts[2] if parts[2] == "draw" else parts[4]
        self.counts[action] += 1
        if self.fail_on and self.fail_on[:2] == (action, self.counts[action]):
            failure = self.fail_on[2]
            if isinstance(failure, Exception):
                raise failure
            return failure
        try:
            return httpx.Response(200, json=self._handle(action, parts, request))
        except FakeDeckError as exc:
            return httpx.Response(404, json={"success": False, "error": str(exc)})

    def _handle(self, action: str, parts: list[str], request: httpx.Request) -> dict[str, Any]:
        t = self.table
        if action == "new":
            deck = t.create_deck()
            return {"success": True, "deck_id": deck.deck_id, "remaining": deck.remaining, "shuffled": True}
        deck_id = parts[1]
        if action == "draw":
            drawn = t.draw_one(deck_id)
            return {"success": True, "deck_id": deck_id, "cards": [_card_json(drawn.card)], "remaining": drawn.remaining}
        name = parts[3]
        if action == "add":
            for code in request.url.params["cards"].split(","):
                t.add_to_pile(deck_id, name, Card.from_api({"code": code, "image": ""}))
        listed = t.list_pile(deck_id, name)
        info: dict[str, Any] = {"remaining": listed.remaining}
        if action == "list":
            info["cards"] = [_card_json(c) for c in listed.cards or ()]
        return {"success": True, "deck_id": deck_id, "remaining": 0, "piles": {name: info}}


def _card_json(card: Card) -> dict[str, Any]:
    url = f"https://deckofcardsapi.com/static/img/{card.code}.png"
    return {"code": card.code, "image": url, "value": card.rank, "suit": card.suit}


def sdk_table(api: FakeHttpApi) -> SdkDeckTable:
    client = DeckOfCardsClient(client=httpx.Client(transport=httpx.MockTransport(api)), retry_delay=0)
    return SdkDeckTable(client)


# Ledger


def test_console_lines_match_the_spec_examples() -> None:
    def ev(seq: int, name: str, **data: Any) -> Event:
        return Event(seq=seq, ts="t", game_id="g", deck_id="d", event=name, data=data)

    assert format_event(ev(4, "CARD_DRAWN", card="KH", deck_remaining=48)) == "#004 DRAWN KH (deck: 48 left)"
    assert format_event(ev(5, "PILE_STARTED", pile="pile-2", reason="king")) == "#005 PILE pile-2 started (king)"
    assert (
        format_event(ev(6, "CARD_DISCARDED", card="KH", pile="pile-2", pile_size=1, face_down=True))
        == "#006 DISCARDED KH → pile-2 [face down] (pile-2: 1 card)"
    )
    assert format_event(ev(7, "CARD_DISCARDED", card="2C", pile="pile-2", pile_size=2, face_down=True)).endswith(
        "(pile-2: 2 cards)"
    )


def test_ledger_file_has_one_json_object_per_event(tmp_path: Path) -> None:
    code, _, err = run(FakeDeckTable(["2C", "KH", "3D"]), tmp_path)
    assert code == 0
    lines = read_ledger(tmp_path)
    assert [line["seq"] for line in lines] == list(range(1, len(lines) + 1))
    assert [line["event"] for line in lines] == [
        "GAME_STARTED", "DECK_CREATED",
        "CARD_DRAWN", "PILE_STARTED", "CARD_DISCARDED",
        "CARD_DRAWN", "PILE_STARTED", "CARD_DISCARDED",
        "CARD_DRAWN", "CARD_DISCARDED",
        "GAME_COMPLETED", "RECONCILIATION",
    ]  # fmt: skip
    assert list(lines[4]) == ["seq", "ts", "game_id", "deck_id", "event", "card", "pile", "pile_size", "face_down"]
    assert lines[0]["deck_id"] is None and lines[1]["deck_id"] == "offline-fixed"
    assert lines[-1] | {"ts": None} == {
        "seq": 12, "ts": None, "game_id": lines[0]["game_id"], "deck_id": "offline-fixed",
        "event": "RECONCILIATION", "status": "passed", "mismatches": [],
    }  # fmt: skip
    assert len({line["game_id"] for line in lines}) == 1
    assert "#005 DISCARDED 2C → pile-1 [face down] (pile-1: 1 card)" in err


def test_ledger_rejects_gaps_and_never_overwrites(tmp_path: Path) -> None:
    with Ledger(tmp_path, "g1") as ledger:
        ledger.emit("GAME_STARTED", mode="offline")
        with pytest.raises(ValueError, match="expected seq 2"):
            ledger.record(Event(seq=3, ts="t", game_id="g1", deck_id=None, event="X"))
    with pytest.raises(FileExistsError):
        Ledger(tmp_path, "g1")


# Report and reconciliation


def test_card_names() -> None:
    assert [describe(c) for c in ("KH", "0S", "AD", "7C", None)] == [
        "King of Hearts", "10 of Spades", "Ace of Diamonds", "7 of Clubs", "-",
    ]  # fmt: skip


def test_reconcile_passes_when_ledger_and_api_agree() -> None:
    ledger = {"pile-1": ["2C", "3D"], "pile-2": ["KH"]}
    assert reconcile(ledger, {"pile-1": pile("pile-1", "2C", "3D"), "pile-2": pile("pile-2", "KH")}) == ()


def test_reconcile_lists_count_bottom_and_top_differences() -> None:
    ledger = {"pile-1": ["2C", "3D", "4S"], "pile-2": ["KH", "5H"]}
    api = {"pile-1": pile("pile-1", "2C", "3D"), "pile-2": pile("pile-2", "KS", "5H")}
    assert reconcile(ledger, api) == (
        Mismatch("pile-1", "count", 3, 2),
        Mismatch("pile-1", "top", "4S", "3D"),
        Mismatch("pile-2", "bottom", "KH", "KS"),
    )


def test_report_renders_like_the_spec() -> None:
    api = {"pile-1": pile("pile-1", "7C", "2H"), "pile-2": pile("pile-2", "KH", "QS")}
    text = Report.from_api(api, ()).render()
    assert text.splitlines() == [
        "Pile    Cards  Bottom          Top",
        "pile-1      2  7 of Clubs      2 of Hearts",
        "pile-2      2  King of Hearts  Queen of Spades",
        "Total 4  Piles: 2  Reconciliation: PASSED",
    ]


class DriftingTable(FakeDeckTable):
    """After the game, the 'server' reports pile-2 with its top card missing."""

    def list_pile(self, deck_id: str, pile: str) -> Pile:
        listed = super().list_pile(deck_id, pile)
        if pile != "pile-2" or not listed.cards:
            return listed
        return Pile(name=pile, remaining=listed.remaining - 1, cards=listed.cards[:-1])


def test_reconciliation_catches_a_mismatch(tmp_path: Path) -> None:
    table = DriftingTable(["2C", "KH", "3D", "4S"])
    code, out, _ = run(table, tmp_path)

    assert code == 1
    report = json.loads(out)
    assert report["reconciliation"] == {
        "status": "failed",
        "mismatches": [
            {"pile": "pile-2", "field": "count", "ledger": 3, "api": 2},
            {"pile": "pile-2", "field": "top", "ledger": "4S", "api": "3D"},
        ],
    }
    assert report["piles"][1] == {"name": "pile-2", "count": 2, "bottom": "KH", "top": "3D"}  # API's view
    last = read_ledger(tmp_path)[-1]
    assert (last["event"], last["status"], len(last["mismatches"])) == ("RECONCILIATION", "failed", 2)


def test_reconciliation_failure_is_listed_in_the_text_report(tmp_path: Path) -> None:
    code, out, _ = run(DriftingTable(["2C", "KH", "3D", "4S"]), tmp_path, json_output=False)
    assert code == 1
    assert "Reconciliation: FAILED" in out
    assert "  pile-2 top: ledger 4 of Spades, API 3 of Diamonds" in out
    assert "#014 RECONCILIATION failed (2 mismatches)" in out


# CLI


def test_offline_same_seed_gives_the_same_game(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runs = []
    for name in ("a", "b"):
        assert main(["play", "--offline", "--seed", "7", "--json", "--log-dir", str(tmp_path / name)]) == 0
        ledger = [{k: v for k, v in line.items() if k not in ("ts", "game_id")} for line in read_ledger(tmp_path / name)]
        runs.append((capsys.readouterr().out, ledger))
    assert runs[0] == runs[1]
    assert runs[0][1][1]["deck_id"] == "offline-7"

    assert main(["play", "--offline", "--seed", "8", "--json", "--log-dir", str(tmp_path / "c")]) == 0
    assert capsys.readouterr().out != runs[0][0]


def test_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["play", "--offline", "--seed", "3", "--json", "--log-dir", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)  # stdout is only the JSON report

    assert set(report) == {"piles", "total_cards", "total_piles", "reconciliation"}
    assert report["total_cards"] == 52 == sum(p["count"] for p in report["piles"])
    assert report["total_piles"] == len(report["piles"]) in (4, 5)
    assert report["reconciliation"] == {"status": "passed", "mismatches": []}
    assert [p["name"] for p in report["piles"]] == [f"pile-{n}" for n in range(1, report["total_piles"] + 1)]
    for p in report["piles"]:
        assert set(p) == {"name", "count", "bottom", "top"}
    assert all(p["bottom"].startswith("K") for p in report["piles"][1:])

    # The JSON agrees with the ledger file, and the event lines went to stderr instead.
    lines = read_ledger(tmp_path)
    discards = [line for line in lines if line["event"] == "CARD_DISCARDED"]
    for p in report["piles"]:
        cards = [d["card"] for d in discards if d["pile"] == p["name"]]
        assert (len(cards), cards[0], cards[-1]) == (p["count"], p["bottom"], p["top"])
    assert "#001 GAME" in captured.err and "Ledger:" in captured.err


def test_text_output_shows_events_then_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["play", "--offline", "--seed", "3", "--log-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("#001 GAME ")
    assert "#002 DECK offline-3 created (52 cards, shuffled)" in out
    assert out.rstrip().splitlines()[-1].startswith("Total 52  Piles: ")
    assert "Reconciliation: PASSED" in out


@pytest.mark.parametrize(
    "argv",
    [["play", "--offline"], ["play", "--seed", "1"], ["play", "--seed", "x", "--offline"], []],
    ids=["offline-without-seed", "seed-without-offline", "bad-seed", "no-command"],
)
def test_bad_arguments_are_rejected(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 2
    capsys.readouterr()


@pytest.mark.parametrize(
    ("method", "ledger_ends_with"),
    [("draw_one", ["CARD_DISCARDED", "ERROR"]), ("list_pile", ["CARD_DISCARDED", "GAME_COMPLETED"])],
    ids=["during-game", "during-report"],
)
def test_unexpected_exception_prints_traceback_and_exits_3(
    method: str,
    ledger_ends_with: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original = getattr(FakeDeckTable, method)
    calls = Counter[str]()

    def buggy(self: FakeDeckTable, *args: Any) -> Any:
        calls[method] += 1
        if calls[method] == 2:
            raise RuntimeError("bug in the table")
        return original(self, *args)

    monkeypatch.setattr(FakeDeckTable, method, buggy)
    assert main(["play", "--offline", "--seed", "3", "--json", "--log-dir", str(tmp_path)]) == 3

    captured = capsys.readouterr()
    assert captured.out == ""  # no report: the run didn't get that far
    assert "Traceback (most recent call last)" in captured.err
    assert captured.err.rstrip().endswith("RuntimeError: bug in the table")
    assert [line["event"] for line in read_ledger(tmp_path)][-2:] == ledger_ends_with


class WatchingStdin(io.StringIO):
    """Fake stdin that records the console line shown just before each wait for Enter."""

    def __init__(self, console: io.StringIO, text: str) -> None:
        super().__init__(text)
        self.console = console
        self.waited_after: list[str] = []

    def readline(self, size: int | None = -1, /) -> str:  # type: ignore[override]
        *_, shown, prompt = self.console.getvalue().split("\n")
        assert prompt == "Press Enter for the next card..."
        self.waited_after.append(shown)
        return super().readline()


def test_step_waits_for_enter_after_each_discard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    console = io.StringIO()
    stdin = WatchingStdin(console, "\n" * 3)
    code = run_game(
        FakeDeckTable(["2C", "KH", "3D"]), mode="offline", log_dir=tmp_path / "a",
        out=console, step=True, stdin=stdin,
    )  # fmt: skip
    assert code == 0
    assert stdin.waited_after == [
        "#005 DISCARDED 2C → pile-1 [face down] (pile-1: 1 card)",
        "#008 DISCARDED KH → pile-2 [face down] (pile-2: 1 card)",
        "#010 DISCARDED 3D → pile-2 [face down] (pile-2: 2 cards)",
    ]

    # Through the CLI flag: one wait per card, and with --json stdout stays pure JSON.
    monkeypatch.setattr("sys.stdin", io.StringIO("\n" * 52))
    assert main(["play", "--offline", "--seed", "3", "--step", "--json", "--log-dir", str(tmp_path / "b")]) == 0
    captured = capsys.readouterr()
    assert captured.err.count("Press Enter for the next card...") == 52
    assert json.loads(captured.out)["total_cards"] == 52


def test_step_stops_waiting_when_stdin_is_closed(tmp_path: Path) -> None:
    out = io.StringIO()
    code = run_game(
        FakeDeckTable(["2C", "KH", "3D"]), mode="offline", log_dir=tmp_path,
        out=out, step=True, stdin=io.StringIO(""),
    )  # fmt: skip
    assert code == 0
    assert out.getvalue().count("Press Enter for the next card...") == 1
    assert "Reconciliation: PASSED" in out.getvalue()


def test_console_script_is_registered() -> None:
    (script,) = [e for e in entry_points(group="console_scripts") if e.name == "apppiles"]
    assert script.value == "apppiles.cli:main"


# API errors


@pytest.mark.parametrize(
    ("action", "failure", "error_type"),
    [
        ("draw", httpx.ReadTimeout("timed out"), "DeckConnectionError"),
        ("draw", httpx.Response(404, json={"success": False, "error": "Deck ID does not exist."}), "DeckApiError"),
        ("add", httpx.Response(503, text="Service Unavailable"), "DeckConnectionError"),
    ],
    ids=["draw-timeout", "draw-expired-deck", "discard-503"],
)
def test_api_error_mid_game(action: str, failure: Reply, error_type: str, tmp_path: Path) -> None:
    api = FakeHttpApi(["2C", "KH", "3D", "4S"], fail_on=(action, 3, failure))
    code, out, err = run(sdk_table(api), tmp_path, mode="live")

    assert code == 2
    assert api.counts[action] == 3  # the failed call was not retried
    assert api.counts["draw"] == 3  # and the game stopped there

    lines = read_ledger(tmp_path)
    error = next(line for line in lines if line["event"] == "ERROR")
    assert error["error_type"] == error_type
    assert error["last_good_seq"] == error["seq"] - 1
    assert lines[-1]["event"] == "RECONCILIATION" and lines[-1]["status"] == "not_run"
    assert "GAME_COMPLETED" not in [line["event"] for line in lines]

    # Partial report from the ledger: 2C on pile-1 and KH on pile-2 were placed before the failure.
    report = json.loads(out)
    assert report["piles"] == [
        {"name": "pile-1", "count": 1, "bottom": "2C", "top": "2C"},
        {"name": "pile-2", "count": 1, "bottom": "KH", "top": "KH"},
    ]
    assert report["reconciliation"] == {"status": "not_run", "mismatches": []}
    assert f"ERROR {error_type}" in err


def test_api_error_mid_game_text_report_says_it_is_partial(tmp_path: Path) -> None:
    api = FakeHttpApi(["2C", "KH", "3D"], fail_on=("draw", 2, httpx.ConnectError("network down")))
    code, out, _ = run(sdk_table(api), tmp_path, mode="live", json_output=False)
    assert code == 2
    assert "Partial report from the ledger: the game stopped early." in out
    assert "Total 1  Piles: 1  Reconciliation: NOT RUN" in out


def test_list_pile_failure_after_retries_reports_from_ledger(tmp_path: Path) -> None:
    api = FakeHttpApi(["2C", "KH", "3D"])

    def always_fail_list(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/list/"):
            api.counts["list"] += 1
            return httpx.Response(503, text="Service Unavailable")
        return api(request)

    client = DeckOfCardsClient(client=httpx.Client(transport=httpx.MockTransport(always_fail_list)), retry_delay=0)
    code, out, _ = run(SdkDeckTable(client), tmp_path, mode="live")

    assert code == 2
    assert api.counts["list"] == 3  # the SDK retried list_pile: 3 attempts in total
    events = [line["event"] for line in read_ledger(tmp_path)]
    assert events[-3:] == ["GAME_COMPLETED", "ERROR", "RECONCILIATION"]
    report = json.loads(out)
    assert report["reconciliation"]["status"] == "not_run"
    assert report["total_cards"] == 3  # from the ledger


def test_deck_creation_failure(tmp_path: Path) -> None:
    api = FakeHttpApi(["2C"])

    def no_new_decks(request: httpx.Request) -> httpx.Response:
        if "/new/" in request.url.path:
            api.counts["new"] += 1
            raise httpx.ConnectError("down")
        return api(request)

    client = DeckOfCardsClient(client=httpx.Client(transport=httpx.MockTransport(no_new_decks)), retry_delay=0)
    code, out, _ = run(SdkDeckTable(client), tmp_path, mode="live")
    assert code == 2
    assert api.counts["new"] == 3  # new_deck is retried by the SDK
    assert [line["event"] for line in read_ledger(tmp_path)] == ["GAME_STARTED", "ERROR", "RECONCILIATION"]
    assert json.loads(out)["piles"] == []


# Adapter


def test_adapter_plays_a_full_game_through_the_sdk(tmp_path: Path) -> None:
    api = FakeHttpApi(list(STANDARD_DECK))
    code, out, _ = run(sdk_table(api), tmp_path, mode="live")
    assert code == 0
    assert api.counts == {"new": 1, "draw": 52, "add": 52, "list": 5}
    assert json.loads(out)["total_cards"] == 52


def test_adapter_rejects_a_draw_without_exactly_one_card() -> None:
    class EmptyDraw(FakeHttpApi):
        def _handle(self, action: str, parts: list[str], request: httpx.Request) -> dict[str, Any]:
            body = super()._handle(action, parts, request)
            return {**body, "cards": []} if action == "draw" else body

    table = sdk_table(EmptyDraw(["2C"]))
    deck = table.create_deck()
    with pytest.raises(GameError, match="Expected one card"):
        table.draw_one(deck.deck_id)


def test_adapter_uses_an_unshuffled_partial_deck_when_given_cards() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"success": True, "deck_id": "d", "remaining": 2, "shuffled": False})

    client = DeckOfCardsClient(client=httpx.Client(transport=httpx.MockTransport(handler)))
    SdkDeckTable(client, cards=["KH", "2C"]).create_deck()
    SdkDeckTable(client).create_deck()
    assert [(r.url.path, dict(r.url.params)) for r in requests] == [
        ("/api/deck/new/", {"cards": "KH,2C"}),
        ("/api/deck/new/shuffle/", {"deck_count": "1"}),
    ]
