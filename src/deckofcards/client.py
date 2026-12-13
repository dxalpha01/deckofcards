from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from typing import Any, Literal, TypeVar
from urllib.parse import quote

import httpx

from .errors import DeckApiError, DeckConnectionError
from .models import Card, Deck, DrawResult, Pile

DEFAULT_BASE_URL = "https://deckofcardsapi.com"

_CARD_CODE = re.compile(r"^(?:[A2-90JQK][SDCH]|X[12])$")

T = TypeVar("T")
CardLike = str | Card
Cards = CardLike | Iterable[CardLike]
Position = Literal["top", "bottom", "random"]
Parser = Callable[[dict[str, Any]], T]


class DeckOfCardsClient:
    """Thin client for https://deckofcardsapi.com. One method per endpoint, no game logic.

    ``base_url`` is the site root (not ``/api``) because the card-back image lives outside ``/api``.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
        max_attempts: int = 3,
        retry_delay: float = 0.5,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if retry_delay < 0:
            raise ValueError("retry_delay must be >= 0")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.retry_delay = retry_delay
        self._owns_client = client is None
        self._client = client if client is not None else httpx.Client()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> DeckOfCardsClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # Decks

    def new_deck(self, shuffle: bool = True, deck_count: int = 1, jokers: bool = False) -> Deck:
        _check_count(deck_count, "deck_count")
        params: dict[str, str] = {"deck_count": str(deck_count)}
        if jokers:
            params["jokers_enabled"] = "true"
        path = "/deck/new/shuffle/" if shuffle else "/deck/new/"
        return self._with_retries(lambda: self._request(path, params, _deck))

    def new_partial_deck(self, cards: Cards, shuffle: bool = True) -> Deck:
        params = {"cards": _card_param(cards)}
        path = "/deck/new/shuffle/" if shuffle else "/deck/new/"
        return self._with_retries(lambda: self._request(path, params, _deck))

    def draw(self, deck_id: str, count: int = 1) -> DrawResult:
        _check_count(count)
        path = f"/deck/{_segment(deck_id, 'deck_id')}/draw/"
        return self._request(path, {"count": str(count)}, _draw_result)

    def shuffle(self, deck_id: str, remaining_only: bool = False) -> Deck:
        params = {"remaining": "true"} if remaining_only else {}
        return self._request(f"/deck/{_segment(deck_id, 'deck_id')}/shuffle/", params, _deck)

    def return_cards(
        self, deck_id: str, pile: str | None = None, cards: Cards | None = None
    ) -> Deck:
        path = f"/deck/{_segment(deck_id, 'deck_id')}"
        if pile is not None:
            path += f"/pile/{_segment(pile, 'pile')}"
        params = {"cards": _card_param(cards)} if cards is not None else {}
        return self._request(path + "/return/", params, _deck)

    # Piles

    def add_to_pile(self, deck_id: str, pile: str, cards: Cards) -> Pile:
        params = {"cards": _card_param(cards)}
        return self._request(_pile_path(deck_id, pile, "add/"), params, _pile_parser(pile))

    def shuffle_pile(self, deck_id: str, pile: str) -> Pile:
        return self._request(_pile_path(deck_id, pile, "shuffle/"), {}, _pile_parser(pile))

    def list_pile(self, deck_id: str, pile: str) -> Pile:
        path = _pile_path(deck_id, pile, "list/")
        parse = _pile_parser(pile, with_cards=True)
        return self._with_retries(lambda: self._request(path, {}, parse))

    def draw_from_pile(
        self,
        deck_id: str,
        pile: str,
        count: int = 1,
        cards: Cards | None = None,
        position: Position = "top",
    ) -> DrawResult:
        if position not in ("top", "bottom", "random"):
            raise ValueError(f"position must be 'top', 'bottom' or 'random', not {position!r}")
        if cards is not None:
            if position != "top":
                raise ValueError("cards can only be combined with position='top'")
            params = {"cards": _card_param(cards)}
        else:
            _check_count(count)
            params = {"count": str(count)}
        suffix = "draw/" if position == "top" else f"draw/{position}/"
        return self._request(_pile_path(deck_id, pile, suffix), params, _draw_result)

    # Static

    def card_back_url(self) -> str:
        return f"{self.base_url}/static/img/back.png"

    # Transport

    def _request(self, path: str, params: dict[str, str], parse: Parser[T]) -> T:
        try:
            response = self._client.get(
                f"{self.base_url}/api{path}", params=params, timeout=self.timeout
            )
        except httpx.HTTPError as exc:
            raise DeckConnectionError(f"Request to {path} failed: {exc}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise DeckConnectionError(
                f"Non-JSON response from {path} (HTTP {response.status_code})"
            ) from exc
        if not isinstance(data, dict):
            raise DeckApiError(
                f"Unexpected response shape from {path}: expected a JSON object",
                response.status_code,
            )
        if data.get("success") is not True:
            message = str(data.get("error") or "API reported success=false without an error message")
            raise DeckApiError(message, response.status_code)
        try:
            return parse(data)
        except (LookupError, TypeError, ValueError, AttributeError) as exc:
            raise DeckApiError(
                f"Unexpected response shape from {path}: {exc!r}", response.status_code
            ) from exc

    def _with_retries(self, call: Callable[[], T]) -> T:
        for attempt in range(1, self.max_attempts + 1):
            try:
                return call()
            except (DeckConnectionError, DeckApiError) as exc:
                retryable = isinstance(exc, DeckConnectionError) or exc.status_code >= 500
                if not retryable or attempt == self.max_attempts:
                    raise
                time.sleep(self.retry_delay * 2 ** (attempt - 1))
        raise AssertionError("unreachable")


def _check_count(value: int, name: str = "count") -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer >= 1, got {value!r}")


def _segment(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return quote(value, safe="")


def _pile_path(deck_id: str, pile: str, suffix: str) -> str:
    return f"/deck/{_segment(deck_id, 'deck_id')}/pile/{_segment(pile, 'pile')}/{suffix}"


def _card_param(cards: Cards) -> str:
    if isinstance(cards, str | Card):
        cards = [cards]
    codes = [c.code if isinstance(c, Card) else str(c).strip().upper() for c in cards]
    if not codes:
        raise ValueError("cards must not be empty")
    bad = [c for c in codes if not _CARD_CODE.match(c)]
    if bad:
        raise ValueError(f"Invalid card code(s): {', '.join(bad)}")
    return ",".join(codes)


def _deck(data: dict[str, Any]) -> Deck:
    shuffled = data.get("shuffled")
    return Deck(
        deck_id=str(data["deck_id"]),
        remaining=int(data["remaining"]),
        shuffled=None if shuffled is None else bool(shuffled),
    )


def _draw_result(data: dict[str, Any]) -> DrawResult:
    remaining = data.get("remaining")
    return DrawResult(
        deck_id=str(data["deck_id"]),
        cards=tuple(Card.from_api(c) for c in data["cards"]),
        remaining=None if remaining is None else int(remaining),
    )


def _pile_parser(name: str, with_cards: bool = False) -> Parser[Pile]:
    def parse(data: dict[str, Any]) -> Pile:
        info = data["piles"][name]
        cards = tuple(Card.from_api(c) for c in info.get("cards", [])) if with_cards else None
        return Pile(name=name, remaining=int(info["remaining"]), cards=cards)

    return parse
