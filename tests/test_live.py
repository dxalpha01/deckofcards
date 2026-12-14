"""Plays a real game against deckofcardsapi.com. Skipped by default; run with:  pytest -m live"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from apppiles.adapter import SdkDeckTable
from apppiles.cli import run_game
from deckofcards import DeckOfCardsClient

pytestmark = pytest.mark.live

# Unshuffled partial decks draw in the order listed (verified by spike.sh), so the game is
# fully predictable: King first, two Kings in a row, and a ten.
ORDER = ["KH", "0S", "2C", "KS", "KD", "AD", "3H"]


def test_live_game_with_a_known_deck_order(tmp_path: Path) -> None:
    out, err = io.StringIO(), io.StringIO()
    with DeckOfCardsClient() as client:
        code = run_game(
            SdkDeckTable(client, cards=ORDER),
            mode="live",
            log_dir=tmp_path,
            json_output=True,
            out=out,
            err=err,
        )

    assert code == 0, err.getvalue()
    assert json.loads(out.getvalue()) == {
        "piles": [
            {"name": "pile-1", "count": 3, "bottom": "KH", "top": "2C"},
            {"name": "pile-2", "count": 1, "bottom": "KS", "top": "KS"},
            {"name": "pile-3", "count": 3, "bottom": "KD", "top": "3H"},
        ],
        "total_cards": 7,
        "total_piles": 3,
        "reconciliation": {"status": "passed", "mismatches": []},
    }

    (log,) = tmp_path.glob("game-*.jsonl")
    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert lines[1]["event"] == "DECK_CREATED"
    assert (lines[1]["remaining"], lines[1]["shuffled"]) == (7, False)
    assert [line["card"] for line in lines if line["event"] == "CARD_DRAWN"] == ORDER
    assert [(line["pile"], line["reason"]) for line in lines if line["event"] == "PILE_STARTED"] == [
        ("pile-1", "first_card"),
        ("pile-2", "king"),
        ("pile-3", "king"),
    ]
