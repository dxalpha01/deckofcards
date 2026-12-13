Piles are created lazily, so the first card always starts pile-1, even when it is a King: The reason for this is it avoids an empty pile-1 when the first card is a King. Satisfies the condition: the King is the first card of a newly started pile and makes sure no pile is empty

"Face down" is modelled in the app, not the API. The API has no face-up/face-down concept. Each discarded card is recorded in the ledger with face_down: true, and the console shows [face down]: The rule needs the player to see the card to spot Kings, so the card's identity is in the audit log. "Face down" describes the card's state in the pile.

One API call per card for drawing and one per card for discarding (~104 calls), with no batching: This is because the task says 'one by one', batching would have been faster though but it would not reflect the brief

The API is the source of truth for the report; the ledger is the independent check: This would shows the SDK is reading real remote state, and catches any drift between what the app thinks happened and what the server holds.

Draw and discard calls are never retried automatically: A draw that times out on the client may still have succeeded on the server, retrying would silently lose a card. Failing loudly with the ledger intact is safer and easier to spot.

King detection uses the card code (code[0] == "K"), not the value string because the API returns value in different formats from different endpoints; the code format is stable.

The SDK knows nothing about the game so that it keeps the SDK reusable and lets the engine be tested with an in memory fake deck

Trust success, not the HTTP status. The evidence is the overdraw case, which returns 200 even though it failed.

Captured fixtures take priority over the docs. The evidence is A2.
