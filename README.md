# deckofcards

SDK and App for Deck Of Cards API

The SDK is thin. It has one method per endpoint and returns dataclasses (Card, Deck, Pile). The SDK smooths over the API's quirks, such as string-versus-number counts and the 0 code for ten, so the app never sees them. It raises typed errors and has a timeout plus a small retry.

The game engine is pure logic behind a small interface (a Protocol with draw_one(), add_to_pile(), list_pile()). Production uses the real SDK. Tests use an in-memory fake deck that you can arrange in a known order, for example "King first", "four Kings in a row" or "no Kings until the end". That makes your edge cases deterministic, which a live shuffled API can never be.

The log is an append-only ledger of events (DECK_CREATED, CARD_DRAWN, CARD_DISCARDED, PILE_STARTED) as JSON lines, with readable lines on the console. The report is built from the API and checked against the ledger.
