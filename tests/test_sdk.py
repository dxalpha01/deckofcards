from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from deckofcards import (
    Card,
    Deck,
    DeckApiError,
    DeckConnectionError,
    DeckOfCardsClient,
    DrawResult,
    Pile,
)

FIXTURES = Path(__file__).parent / "fixtures"

Reply = httpx.Response | Exception


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def deck_of(name: str) -> str:
    """The deck ID captured in a fixture, so tests survive re-running spike.sh."""
    return str(fixture(name)["deck_id"])


def codes_of(name: str) -> list[str]:
    return [c["code"] for c in fixture(name)["cards"]]


# The 3-card AS/2S/3S deck that spike.sh uses for draws, piles and errors.
DECK_ID = deck_of("new_deck_partial")


def reply(body: str | dict[str, Any], status: int = 200) -> httpx.Response:
    """A JSON response built from a fixture name or an inline payload."""
    payload = fixture(body) if isinstance(body, str) else body
    return httpx.Response(status, json=payload)


class FakeApi:
    """MockTransport handler that returns queued replies in order and records every request."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.replies:
            raise AssertionError(f"Unexpected request: {request.url}")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]


def make_client(api: FakeApi, **kwargs: Any) -> DeckOfCardsClient:
    kwargs.setdefault("retry_delay", 0)
    return DeckOfCardsClient(client=httpx.Client(transport=httpx.MockTransport(api)), **kwargs)


def params(request: httpx.Request) -> dict[str, str]:
    return dict(request.url.params)


# Models


def test_cards_from_a_full_unshuffled_deck_with_jokers() -> None:
    cards = [Card.from_api(c) for c in fixture("draw_jokers")["cards"]]
    assert len(cards) == 54
    spades = [c for c in cards if c.suit == "SPADES"]
    assert [c.rank for c in spades] == ["A", *map(str, range(2, 11)), "J", "Q", "K"]
    assert {c.suit for c in cards} == {"SPADES", "DIAMONDS", "CLUBS", "HEARTS", "BLACK", "RED"}
    assert [c.code for c in cards if c.is_king] == ["KS", "KD", "KC", "KH"]


def test_card_image_is_taken_from_the_response() -> None:
    # The API names the ace of diamonds image aceDiamonds.png, not AD.png.
    raw = next(c for c in fixture("draw_jokers")["cards"] if c["code"] == "AD")
    assert Card.from_api(raw).image == raw["image"]
    assert raw["image"].endswith("/aceDiamonds.png")


def test_ten_rank_is_normalised_from_zero() -> None:
    raw = next(c for c in fixture("draw_ten")["cards"] if c["code"] == "0H")
    card = Card.from_api(raw)
    assert (card.code, card.rank, card.suit) == ("0H", "10", "HEARTS")


def test_is_king_uses_code() -> None:
    cards = {c.code: c for c in map(Card.from_api, fixture("draw_ten")["cards"])}
    assert cards["KH"].is_king
    assert not cards["0H"].is_king
    assert not cards["AS"].is_king


def test_jokers_have_rank_joker_and_colour_suit() -> None:
    raw = [c for c in fixture("draw_jokers")["cards"] if c["code"].startswith("X")]
    jokers = [Card.from_api(c) for c in raw]
    assert [(j.code, j.rank, j.suit, j.is_king) for j in jokers] == [
        ("X1", "JOKER", "BLACK", False),
        ("X2", "JOKER", "RED", False),
    ]


def test_pile_top_and_bottom_follow_bottom_to_top_ordering() -> None:
    api = FakeApi(reply("pile_list"))
    pile = make_client(api).list_pile(deck_of("pile_list"), "discard")
    assert pile.bottom is not None and pile.top is not None
    # Cross-check against the captured top/bottom pile draws of the same pile.
    assert pile.bottom.code == codes_of("pile_draw_bottom")[0] == "AS"
    assert pile.top.code == codes_of("pile_draw_top")[0] == "3S"


def test_pile_top_and_bottom_are_none_without_cards() -> None:
    assert Pile(name="p", remaining=2).top is None
    assert Pile(name="p", remaining=0, cards=()).bottom is None


@pytest.mark.parametrize(
    ("obj", "field"),
    [
        (Card(code="AS", rank="A", suit="SPADES", image="x"), "code"),
        (Deck(deck_id="d", remaining=1, shuffled=True), "remaining"),
        (Pile(name="p", remaining=1), "remaining"),
        (DrawResult(deck_id="d", cards=()), "remaining"),
    ],
)
def test_models_are_immutable(obj: object, field: str) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(obj, field, 0)


# Endpoints


def test_new_deck_defaults_to_shuffled_single_deck() -> None:
    api = FakeApi(reply("new_deck_full"))
    deck = make_client(api).new_deck()
    assert deck == Deck(deck_id=deck_of("new_deck_full"), remaining=52, shuffled=True)
    assert api.last.method == "GET"
    assert api.last.url.path == "/api/deck/new/shuffle/"
    assert params(api.last) == {"deck_count": "1"}


def test_new_deck_unshuffled_with_jokers() -> None:
    api = FakeApi(reply("new_deck_jokers"))
    deck = make_client(api).new_deck(shuffle=False, jokers=True)
    assert deck == Deck(deck_id=deck_of("new_deck_jokers"), remaining=54, shuffled=False)
    assert api.last.url.path == "/api/deck/new/"
    assert params(api.last) == {"deck_count": "1", "jokers_enabled": "true"}


def test_new_deck_sends_deck_count() -> None:
    api = FakeApi(reply("new_deck_full"))
    make_client(api).new_deck(deck_count=6)
    assert params(api.last) == {"deck_count": "6"}


def test_new_partial_deck() -> None:
    api = FakeApi(reply("new_deck_partial"))
    deck = make_client(api).new_partial_deck(["AS", "2s", " 3S "])
    assert deck == Deck(deck_id=DECK_ID, remaining=3, shuffled=True)
    assert api.last.url.path == "/api/deck/new/shuffle/"
    assert params(api.last) == {"cards": "AS,2S,3S"}


def test_unshuffled_partial_deck_draws_in_listed_order() -> None:
    api = FakeApi(reply("new_deck_partial_unshuffled"), reply("draw_ten"))
    client = make_client(api)
    deck = client.new_partial_deck(["0H", "KH", "AS"], shuffle=False)
    assert deck == Deck(deck_id=deck_of("new_deck_partial_unshuffled"), remaining=3, shuffled=False)
    assert api.last.url.path == "/api/deck/new/"
    assert params(api.last) == {"cards": "0H,KH,AS"}

    result = client.draw(deck.deck_id, count=3)
    assert [c.code for c in result.cards] == ["0H", "KH", "AS"]


def test_new_partial_deck_accepts_card_objects() -> None:
    api = FakeApi(reply("new_deck_partial"))
    ace = Card(code="AS", rank="A", suit="SPADES", image="x")
    make_client(api).new_partial_deck([ace, "KH"])
    assert params(api.last) == {"cards": "AS,KH"}


def test_draw() -> None:
    api = FakeApi(reply("draw"))
    result = make_client(api).draw(DECK_ID, count=3)
    assert api.last.url.path == f"/api/deck/{DECK_ID}/draw/"
    assert params(api.last) == {"count": "3"}
    assert result.deck_id == deck_of("draw")
    # The deck was shuffled, so the order is whatever spike.sh captured.
    assert [c.code for c in result.cards] == codes_of("draw")
    assert sorted(c.code for c in result.cards) == ["2S", "3S", "AS"]
    assert result.remaining == 0 and isinstance(result.remaining, int)


@pytest.mark.parametrize(
    ("remaining_only", "fixture_name", "expected_params"),
    [(False, "shuffle", {}), (True, "shuffle_remaining", {"remaining": "true"})],
)
def test_shuffle(remaining_only: bool, fixture_name: str, expected_params: dict[str, str]) -> None:
    deck_id = deck_of(fixture_name)
    api = FakeApi(reply(fixture_name))
    deck = make_client(api).shuffle(deck_id, remaining_only=remaining_only)
    assert deck == Deck(deck_id=deck_id, remaining=fixture(fixture_name)["remaining"], shuffled=True)
    assert api.last.url.path == f"/api/deck/{deck_id}/shuffle/"
    assert params(api.last) == expected_params


def test_add_to_pile_one_card_at_a_time() -> None:
    api = FakeApi(reply("pile_add_1"), reply("pile_add_2"), reply("pile_add_3"))
    client = make_client(api)
    piles = [client.add_to_pile(DECK_ID, "discard", [code]) for code in ("AS", "2S", "3S")]
    assert piles == [Pile(name="discard", remaining=n) for n in (1, 2, 3)]
    assert [r.url.path for r in api.requests] == [f"/api/deck/{DECK_ID}/pile/discard/add/"] * 3
    assert [params(r) for r in api.requests] == [{"cards": c} for c in ("AS", "2S", "3S")]


def test_add_to_pile_accepts_a_single_card() -> None:
    api = FakeApi(reply("pile_add_1"))
    ace = next(c for c in map(Card.from_api, fixture("draw")["cards"]) if c.code == "AS")
    make_client(api).add_to_pile(DECK_ID, "discard", ace)
    assert params(api.last) == {"cards": "AS"}


def test_shuffle_pile() -> None:
    deck_id = deck_of("shuffle_pile")
    api = FakeApi(reply("shuffle_pile"))
    pile = make_client(api).shuffle_pile(deck_id, "discard")
    assert pile == Pile(name="discard", remaining=3)
    assert api.last.url.path == f"/api/deck/{deck_id}/pile/discard/shuffle/"


def test_list_pile() -> None:
    api = FakeApi(reply("pile_list"))
    pile = make_client(api).list_pile(DECK_ID, "discard")
    assert api.last.url.path == f"/api/deck/{DECK_ID}/pile/discard/list/"
    assert pile.name == "discard"
    assert pile.remaining == 3
    assert pile.cards is not None
    assert [c.code for c in pile.cards] == ["AS", "2S", "3S"]


def test_counts_sent_as_strings_are_converted_to_int() -> None:
    # Shape of the docs' pile list example: the live API never quotes counts, so there is no fixture.
    ten = fixture("draw_ten")["cards"][0]
    body = {
        "success": True,
        "deck_id": DECK_ID,
        "remaining": "42",
        "piles": {
            "player1": {"remaining": "3"},
            "player2": {"remaining": "1", "cards": [ten]},
        },
    }
    api = FakeApi(reply(body), reply({**fixture("draw"), "remaining": "0"}))
    client = make_client(api)
    pile = client.list_pile(DECK_ID, "player2")
    assert pile.remaining == 1 and isinstance(pile.remaining, int)
    assert client.draw(DECK_ID, 3).remaining == 0


@pytest.mark.parametrize(
    ("position", "fixture_name", "path_suffix"),
    [
        ("top", "pile_draw_top", "draw/"),
        ("bottom", "pile_draw_bottom", "draw/bottom/"),
        ("random", "pile_draw_top", "draw/random/"),
    ],
)
def test_draw_from_pile_positions(position: Any, fixture_name: str, path_suffix: str) -> None:
    api = FakeApi(reply(fixture_name))
    result = make_client(api).draw_from_pile(DECK_ID, "discard", position=position)
    assert api.last.url.path == f"/api/deck/{DECK_ID}/pile/discard/{path_suffix}"
    assert params(api.last) == {"count": "1"}
    assert [c.code for c in result.cards] == codes_of(fixture_name)
    assert result.remaining is None  # pile draws have no top-level remaining


def test_draw_from_pile_specific_cards() -> None:
    api = FakeApi(reply("pile_draw_bottom"))
    result = make_client(api).draw_from_pile(DECK_ID, "discard", cards=["as"])
    assert api.last.url.path == f"/api/deck/{DECK_ID}/pile/discard/draw/"
    assert params(api.last) == {"cards": "AS"}
    assert [c.code for c in result.cards] == ["AS"]


def test_return_drawn_cards_to_deck() -> None:
    deck_id = deck_of("return_deck")
    api = FakeApi(reply("return_deck"))
    deck = make_client(api).return_cards(deck_id)
    assert deck == Deck(deck_id=deck_id, remaining=3, shuffled=None)
    assert api.last.url.path == f"/api/deck/{deck_id}/return/"
    assert params(api.last) == {}


def test_return_pile_to_deck() -> None:
    deck_id = deck_of("return_pile")
    api = FakeApi(reply("return_pile"))
    deck = make_client(api).return_cards(deck_id, pile="discard")
    assert deck == Deck(deck_id=deck_id, remaining=3, shuffled=None)
    assert api.last.url.path == f"/api/deck/{deck_id}/pile/discard/return/"
    assert params(api.last) == {}


def test_return_specific_cards_from_pile() -> None:
    deck_id = deck_of("return_pile")
    api = FakeApi(reply("return_pile"))
    make_client(api).return_cards(deck_id, pile="discard", cards=["0H", "KH"])
    assert params(api.last) == {"cards": "0H,KH"}


def test_card_back_url_makes_no_request() -> None:
    api = FakeApi()
    assert make_client(api).card_back_url() == "https://deckofcardsapi.com/static/img/back.png"
    assert make_client(api, base_url="http://local/").card_back_url() == (
        "http://local/static/img/back.png"
    )
    assert api.requests == []


# success: false handling


def test_invalid_deck_raises_api_error_with_404() -> None:
    api = FakeApi(reply("error_invalid_deck", status=404))
    with pytest.raises(DeckApiError) as info:
        make_client(api).draw("not-a-real-deck")
    assert info.value.message == "Deck ID does not exist."
    assert info.value.status_code == 404


def test_overdraw_with_http_200_still_raises_api_error() -> None:
    api = FakeApi(reply("error_overdraw", status=200))
    with pytest.raises(DeckApiError) as info:
        make_client(api).draw(deck_of("error_overdraw"), count=5)
    assert info.value.message == "Not enough cards remaining to draw 5 additional"
    assert info.value.status_code == 200


CallMethod = Callable[[DeckOfCardsClient], object]

ALL_METHODS: dict[str, CallMethod] = {
    "new_deck": lambda c: c.new_deck(),
    "new_partial_deck": lambda c: c.new_partial_deck(["AS"]),
    "draw": lambda c: c.draw(DECK_ID),
    "shuffle": lambda c: c.shuffle(DECK_ID),
    "add_to_pile": lambda c: c.add_to_pile(DECK_ID, "discard", ["AS"]),
    "shuffle_pile": lambda c: c.shuffle_pile(DECK_ID, "discard"),
    "list_pile": lambda c: c.list_pile(DECK_ID, "discard"),
    "draw_from_pile": lambda c: c.draw_from_pile(DECK_ID, "discard"),
    "return_cards": lambda c: c.return_cards(DECK_ID),
}
RETRIED = {"new_deck", "new_partial_deck", "list_pile"}
NOT_RETRIED = sorted(set(ALL_METHODS) - RETRIED)


@pytest.mark.parametrize("method", sorted(ALL_METHODS))
def test_every_method_checks_success_on_http_200(method: str) -> None:
    api = FakeApi(reply("error_overdraw", status=200))
    with pytest.raises(DeckApiError) as info:
        ALL_METHODS[method](make_client(api))
    assert info.value.status_code == 200
    assert len(api.requests) == 1


def test_missing_success_field_is_treated_as_failure() -> None:
    body = {k: v for k, v in fixture("shuffle").items() if k != "success"}
    api = FakeApi(reply(body))
    with pytest.raises(DeckApiError):
        make_client(api).shuffle(DECK_ID)


# Unexpected response shapes


@pytest.mark.parametrize(
    ("body", "call"),
    [
        ({"success": True, "remaining": 1}, ALL_METHODS["draw"]),
        ({"success": True, "deck_id": DECK_ID, "cards": [{"code": "AS"}]}, ALL_METHODS["draw"]),
        ({**fixture("draw"), "cards": [{"code": "", "image": "x"}]}, ALL_METHODS["draw"]),
        ({**fixture("pile_add_1"), "piles": {}}, ALL_METHODS["add_to_pile"]),
        ({**fixture("shuffle"), "remaining": "lots"}, ALL_METHODS["shuffle"]),
        (["not", "an", "object"], ALL_METHODS["draw"]),
    ],
    ids=["missing-deck-id", "card-missing-image", "empty-code", "pile-missing", "bad-count", "json-list"],
)
def test_valid_json_in_unexpected_shape_raises_api_error(body: Any, call: CallMethod) -> None:
    api = FakeApi(httpx.Response(200, json=body))
    with pytest.raises(DeckApiError) as info:
        call(make_client(api))
    assert info.value.status_code == 200
    assert "Unexpected response shape" in info.value.message


# Connection errors


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("timed out"),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(502, text="Bad Gateway"),
    ],
    ids=["connect-error", "timeout", "html-200", "html-502"],
)
def test_network_failures_and_non_json_raise_connection_error(failure: Reply) -> None:
    api = FakeApi(failure)
    with pytest.raises(DeckConnectionError):
        make_client(api).draw(DECK_ID)


# Retries


@pytest.mark.parametrize("method", sorted(RETRIED))
def test_safe_methods_retry_after_connection_errors(method: str) -> None:
    success = {
        "new_deck": "new_deck_full",
        "new_partial_deck": "new_deck_partial",
        "list_pile": "pile_list",
    }[method]
    api = FakeApi(httpx.ConnectError("down"), httpx.ReadTimeout("slow"), reply(success))
    ALL_METHODS[method](make_client(api))
    assert len(api.requests) == 3


@pytest.mark.parametrize("method", sorted(RETRIED))
def test_retry_gives_up_after_three_attempts_in_total(method: str) -> None:
    api = FakeApi(*[httpx.ConnectError("down") for _ in range(3)])
    with pytest.raises(DeckConnectionError):
        ALL_METHODS[method](make_client(api))
    assert len(api.requests) == 3  # first try + 2 retries


@pytest.mark.parametrize("attempts", [1, 2])
def test_max_attempts_is_configurable(attempts: int) -> None:
    api = FakeApi(*[httpx.ConnectError("down") for _ in range(attempts)])
    with pytest.raises(DeckConnectionError):
        make_client(api, max_attempts=attempts).list_pile(DECK_ID, "discard")
    assert len(api.requests) == attempts


def test_max_attempts_must_be_positive() -> None:
    with pytest.raises(ValueError):
        DeckOfCardsClient(max_attempts=0)


def test_retry_on_server_error_with_json_body() -> None:
    api = FakeApi(reply({"success": False, "error": "boom"}, status=500), reply("new_deck_full"))
    assert make_client(api).new_deck().deck_id == deck_of("new_deck_full")
    assert len(api.requests) == 2


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ("error_invalid_deck", 404),
        ("error_overdraw", 200),
        ({"success": True, "deck_id": DECK_ID}, 200),
    ],
    ids=["invalid-deck", "overdraw", "bad-shape"],
)
def test_api_errors_below_500_are_not_retried(body: str | dict[str, Any], status: int) -> None:
    api = FakeApi(reply(body, status=status))
    with pytest.raises(DeckApiError):
        make_client(api).list_pile(DECK_ID, "discard")
    assert len(api.requests) == 1


@pytest.mark.parametrize("method", NOT_RETRIED)
@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("timed out"), httpx.Response(503, text="Service Unavailable")],
    ids=["timeout", "503"],
)
def test_draws_adds_returns_and_shuffles_are_never_retried(method: str, failure: Reply) -> None:
    api = FakeApi(failure)
    with pytest.raises(DeckConnectionError):
        ALL_METHODS[method](make_client(api))
    assert len(api.requests) == 1


def test_backoff_is_exponential_and_uses_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("deckofcards.client.time.sleep", sleeps.append)
    api = FakeApi(*[httpx.ConnectError("down") for _ in range(3)])
    with pytest.raises(DeckConnectionError):
        make_client(api, retry_delay=0.5).new_deck()
    assert sleeps == [0.5, 1.0]


# Configuration


def test_default_timeout_is_ten_seconds() -> None:
    api = FakeApi(reply("new_deck_full"))
    make_client(api).new_deck()
    assert api.last.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 10.0)


def test_custom_timeout_and_base_url() -> None:
    api = FakeApi(reply("new_deck_full"))
    make_client(api, timeout=2.5, base_url="http://localhost:8000/").new_deck()
    assert str(api.last.url).startswith("http://localhost:8000/api/deck/new/shuffle/")
    assert api.last.extensions["timeout"]["read"] == 2.5


def test_injected_client_is_not_closed_but_owned_client_is() -> None:
    injected = httpx.Client(transport=httpx.MockTransport(FakeApi()))
    with DeckOfCardsClient(client=injected):
        pass
    assert not injected.is_closed

    owned = DeckOfCardsClient()
    owned.close()
    assert owned._client.is_closed


# Input validation (nothing is sent)

BAD_CALLS: dict[str, CallMethod] = {
    "draw count 0": lambda c: c.draw(DECK_ID, count=0),
    "draw count negative": lambda c: c.draw(DECK_ID, count=-1),
    "draw count bool": lambda c: c.draw(DECK_ID, count=True),
    "draw count float": lambda c: c.draw(DECK_ID, count=1.5),  # type: ignore[arg-type]
    "deck_count 0": lambda c: c.new_deck(deck_count=0),
    "pile draw count 0": lambda c: c.draw_from_pile(DECK_ID, "discard", count=0),
    "bad position": lambda c: c.draw_from_pile(DECK_ID, "discard", position="middle"),  # type: ignore[arg-type]
    "cards with bottom": lambda c: c.draw_from_pile(DECK_ID, "d", cards=["AS"], position="bottom"),
    "ten as 10S": lambda c: c.new_partial_deck(["10S"]),
    "bad rank": lambda c: c.new_partial_deck(["1S"]),
    "bad suit": lambda c: c.add_to_pile(DECK_ID, "discard", ["AX"]),
    "bad joker": lambda c: c.new_partial_deck(["X3"]),
    "empty code": lambda c: c.new_partial_deck([""]),
    "no cards": lambda c: c.new_partial_deck([]),
    "no cards to add": lambda c: c.add_to_pile(DECK_ID, "discard", []),
    "empty pile name": lambda c: c.add_to_pile(DECK_ID, "", ["AS"]),
    "blank pile name": lambda c: c.list_pile(DECK_ID, "   "),
    "empty return pile": lambda c: c.return_cards(DECK_ID, pile=""),
    "empty deck id": lambda c: c.draw(""),
}


@pytest.mark.parametrize("call", BAD_CALLS.values(), ids=BAD_CALLS.keys())
def test_invalid_input_is_rejected_before_any_request(call: CallMethod) -> None:
    api = FakeApi()
    with pytest.raises(ValueError):
        call(make_client(api))
    assert api.requests == []


def test_every_captured_card_code_passes_validation() -> None:
    codes = codes_of("draw_jokers")
    api = FakeApi(reply("new_deck_partial"))
    make_client(api).new_partial_deck(codes)
    assert params(api.last) == {"cards": ",".join(codes)}


def test_pile_name_is_url_encoded() -> None:
    body = {"success": True, "deck_id": DECK_ID, "remaining": 0, "piles": {"pile 1/a": {"remaining": 1}}}
    api = FakeApi(reply(body))
    pile = make_client(api).add_to_pile(DECK_ID, "pile 1/a", ["AS"])
    assert pile.name == "pile 1/a"
    assert api.last.url.raw_path.startswith(f"/api/deck/{DECK_ID}/pile/pile%201%2Fa/add/".encode())
