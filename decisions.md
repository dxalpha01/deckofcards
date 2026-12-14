Piles are created lazily, so the first card always starts pile-1, even when it is a King: The reason for this is it avoids an empty pile-1 when the first card is a King. Satisfies the condition: the King is the first card of a newly started pile and makes sure no pile is empty

"Face down" is modelled in the app, not the API. The API has no face-up/face-down concept. Each discarded card is recorded in the ledger with face_down: true, and the console shows [face down]: The rule needs the player to see the card to spot Kings, so the card's identity is in the audit log. "Face down" describes the card's state in the pile.

One API call per card for drawing and one per card for discarding (~104 calls), with no batching: This is because the task says 'one by one', batching would have been faster though but it would not reflect the brief

The API is the source of truth for the report, the ledger is the independent check: This shows the SDK is reading real remote state, and catches any drift between what the app thinks happened and what the server holds.

Draw and discard calls are never retried automatically: A draw that times out on the client may still have succeeded on the server, retrying would silently lose a card. Failing loudly with the ledger intact is safer and easier to spot.

King detection uses the card code (code[0] == "K"), not the value string because the code is a fixed two-character format, and the value is display text.

The SDK knows nothing about the game so that it keeps the SDK reusable and lets the engine be tested with an in memory fake deck

Trust success, not the HTTP status. The evidence is the overdraw case, which returns 200 even though it failed.

Captured fixtures take priority over the docs. The evidence is Live counts are numbers but the docs show strings, pile draws have no remaining, returns have no shuffled, error responses aren't documented at all..

SDK

Only safe calls are retried, 3 attempts in total and this is set by max_attempts
Malformed but valid JSON raises DeckApiError, not connection error which means the server answer but not in the shape we expect
Unshuffuled Deck would be Deck.schuffuled = None
Card images are copied from the response and not built from the code
Models are immutable so the list of cared are tuple

Game

PILE_STARTED is logged only after the API confirms the add
pile_size comes from the engine's own count, so the log stays independent of the API, which is what reconciliation needs
Each draw must reduce remaining by exactly 1, otherwise the game stops. This guards against a looping or miscounting API.

App

The log is named after the game ID, not the deck ID, because the deck doesn't exist yet when logging starts.
With --json, event lines go to stderr, so stdout is pure JSON for scripts.
RECONCILIATION is always the last log line, with status not_run after an error.
Offline mode uses an in-memory deck from a seed, for repeatable demos without the network.
The live test plays a 7-card unshuffled deck in a known order, so the real API gives an exact, checkable result.
--step lives only in the CLI, so the engine stays untouched
Minimal dependencies: httpx only at runtime, and argparse from the standard library.
