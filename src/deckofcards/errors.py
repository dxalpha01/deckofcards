from __future__ import annotations


class DeckError(Exception):
    """Base class for all SDK errors."""


class DeckApiError(DeckError):
    """The API answered with ``success: false`` (regardless of HTTP status), or in an unexpected shape."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(f"{message} (HTTP {status_code})")
        self.message = message
        self.status_code = status_code


class DeckConnectionError(DeckError):
    """The request failed at the network level, or the response was not JSON."""
