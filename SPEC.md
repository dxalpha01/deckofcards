Game rules

Setup - Create a new shuffled deck: one standard 52-card deck, no jokers.
No discard pile exists yet. Piles are created lazily, when their first card is placed.

Turn (repeat until the deck is empty)

1. Draw exactly one card from the top of the deck.
2. Decide where it goes:
   - If no pile exists yet, start pile-1 with this card.
   - Else if the card is a King, start a new pile pile-(n+1) with the King as its first (bottom) card.
   - Otherwise, place the card on the current (most recently started) pile.
3. Place the card face down on that pile — exactly one card per pile operation.

End of game
The game ends when the deck reports remaining = 0. The app then produces the report and runs reconciliation.

Rule consequences (used as invariants in tests)
With a full 52-card deck containing four Kings:

- Total cards across all piles = 52, and the deck has 0 remaining.
- Every King is the bottom card of some pile.
- Every pile except possibly pile-1 has a King as its bottom card.
- Number of piles is 5, or 4 if the first card drawn is a King.
- No pile is ever empty.
- Pile names are sequential with no gaps: pile-1 … pile-n.

Decisions

- Face down is tracked by the app, not the API (the API has no face-up/down concept). The card is seen when drawn so Kings can be detected; each discard is logged with face_down: true.
- Kings are detected by card code (code starts with "K"), not the value string.
- One API call per draw and one per discard, no batching, because the brief says "one by one".

SDK specification (deckofcards package)

Method Endpoint
Method: new_deck(shuffle=True, deck_count=1, jokers=False) Endpoint: /deck/new/ or /deck/new/shuffle/
Method: new_partial_deck(cards, shuffle=True) Endpoint: /deck/new/shuffle/?cards=… (shuffled) or /deck/new/?cards=… (unshuffled)
Method: draw(deck_id, count=1) Endpoint: /deck/<id>/draw/
Method: shuffle(deck_id, remaining_only=False) Endpoint: /deck/<id>/shuffle/
Method: add_to_pile(deck_id, pile, cards) Endpoint: /deck/<id>/pile/<pile>/add/
Method: shuffle_pile(deck_id, pile) Endpoint: /deck/<id>/pile/<pile>/shuffle/
Method: list_pile(deck_id, pile) Endpoint: /deck/<id>/pile/<pile>/list/
Method: draw_from_pile(deck_id, pile, count=1, cards=None, position="top") Endpoint: /deck/<id>/pile/<pile>/draw/ (top), /deck/<id>/pile/<pile>/draw/bottom/, /deck/<id>/pile/<pile>/draw/random/
Method: return_cards(deck_id, pile=None, cards=None) Endpoint: /deck/<id>/return/ or /deck/<id>/pile/<pile>/return/
Method: card_back_url() Endpoint: /static/img/back.png

Models (immutable dataclasses)
Card: code, rank (normalised: "10" not "0"), suit (SPADES etc.), image; property is_king.
Deck: deck_id, remaining: int, shuffled: bool | None (None when the response doesn't say, e.g. after a return).
Pile: name, remaining: int, cards: tuple[Card, ...] | None; properties top, bottom (None when the pile has no cards or they weren't listed).
DrawResult: deck_id, cards: tuple[Card, ...], remaining: int | None (absent on pile draws).
Card collections are tuples, so the models stay immutable.

Behaviour

- Python 3.12. Runtime dependency is httpx only. Full type hints throughout.
- Counts are returned as int. The SDK still converts them to int defensively, because the docs' pile list example shows strings. Fields that some endpoints leave out, such as remaining on pile draws, are optional in the models.
- Every response is checked for success, whatever its HTTP status. success: false raises DeckApiError with the API's error message and the status code.
- Network failures and responses that aren't JSON raise DeckConnectionError. A response that is valid JSON but missing expected fields, or isn't a JSON object, raises DeckApiError: the server answered, but not in the shape we expect.
- Retries apply only to new_deck, new_partial_deck and list_pile: 3 attempts in total (max_attempts=3: the first try plus 2 retries), with exponential backoff. Only network errors, non-JSON responses and HTTP 5xx are retried. A success: false below 500 (invalid deck, overdraw) is never retried, because trying again gives the same answer. draw, add_to_pile, draw_from_pile, return_cards and both shuffles are never retried: a draw that times out may already have happened on the server, and retrying would lose a card.
- Configurable base_url and timeout (default 10 s); an httpx.Client can be injected for testing.
- Input validation before any request: count >= 1, valid card code format, non-empty pile name.
- Joker codes X1 and X2 pass validation without a suit. Captured jokers: X1 has value "JOKER" and suit "BLACK"; X2 has value "JOKER" and suit "RED" (draw_jokers.json). Jokers are supported by the SDK but not used by the game.
- Card images are copied from the response, never built from the card code (the ace of diamonds image is aceDiamonds.png, not AD.png).

Verified API behaviour (spike.sh fixtures in tests/fixtures/)

- Pile lists are ordered bottom → top: the last card in the list is the top card.
- remaining is a number in every live response. The docs' pile list example shows strings.
- Pile-draw responses have no top-level remaining (keys: cards, deck_id, piles, success).
- Two failure modes: invalid deck → HTTP 404 + success: false; overdraw → HTTP 200 + success: false. Error behaviour is not documented.
- Where captured fixtures and the docs disagree, the fixtures are the source of truth.
- Unshuffled partial decks (/deck/new/?cards=…) are supported, and cards are drawn in the order listed: the first card listed is the top.
- The ten's code is 0H, with value "10".
- Return responses (from a pile and to the deck) have no shuffled field, although the docs' example shows one. Return to the deck also has no piles. Pile shuffle responses have no shuffled field.
- A deck with jokers has 54 cards. The spike requested it without deck_count; new_deck() always sends deck_count=1, and that exact request has not been checked against the live API.
- Fixtures from shuffled decks (e.g. draw.json) change order on every spike run, so tests read card order from the fixture rather than hard-coding it.

Application specification (apppiles package)
Command line: apppiles play [--json] [--log-dir DIR] [--offline --seed N]

Option Effect
(none) Plays one game against the live API; human-readable console output.
--json Prints the final report as JSON (for scripts/CI). Shape: {"piles": [{"name", "count", "bottom", "top"}], "total_cards", "total_piles", "reconciliation": {"status", "mismatches"}}
--log-dir Where ledger files go (default ./logs).
--offline --seed N Uses the in-memory fake deck shuffled with seed N. Repeatable demo with no network. The fake deck uses the ID offline-<seed>.
--step Pauses after each discard until Enter is pressed (and once before the report). The prompt goes to the same stream as the event lines, so it works with --json. If stdin runs out, it stops pausing and finishes the game.

Exit codes: 0 success · 1 reconciliation failed · 2 API or network error.

Transaction log (ledger) - Written to logs/game-<game_id>.jsonl, one JSON object per line, and echoed to the console in readable form. Every line has: seq (1, 2, 3… no gaps), ts (UTC ISO 8601), game_id, deck_id (null until the deck is created), event.

Event Extra fields
GAME_STARTED mode (live / offline)
DECK_CREATED remaining, shuffled
CARD_DRAWN card, deck_remaining
PILE_STARTED pile, reason (first_card / king)
CARD_DISCARDED card, pile, pile_size, face_down: true
GAME_COMPLETED total_piles, total_cards
RECONCILIATION status (passed / failed / not_run), mismatches
ERROR error_type, message, last_good_seq

Ledger rules

- PILE_STARTED is logged only after the pile add succeeds, but before CARD_DISCARDED, so the ledger never names a pile that doesn't exist on the server.
- pile_size is the engine's own count, not the server's, so the ledger stays independent for reconciliation.
- Each draw must reduce remaining by exactly 1; otherwise the game stops with ERROR (guards against a looping or miscounting API).
- On ERROR the engine re-raises; the CLI decides the exit code.
- The engine uses the SDK's Card, Deck and Pile types as plain data but never calls the SDK.

Example console lines:
#004 DRAWN KH (deck: 48 left)
#005 PILE pile-2 started (king)
#006 DISCARDED KH → pile-2 [face down] (pile-2: 1 card)

Report and reconciliation: After the last card, for every pile the app calls list_pile and reports:
Pile Cards Bottom Top
pile-1 11 7 of Clubs 2 of Hearts
pile-2 9 King of Hearts Queen of Spades
...
Total 52 Piles: 5 Reconciliation: PASSED

Reconciliation compares, for each pile, the card count, bottom card and top card from the API with what the ledger recorded. Any difference is listed and the app exits with code 1.

Error handling

- Draw or discard fails: log ERROR with the last good seq, print a partial report from the ledger, exit 2. No retry.
- list_pile fails during the report: retried by the SDK; if it still fails, report from the ledger, set reconciliation status to not_run, exit 2.
- An expired deck is expected to return the same error as an invalid one ("Deck ID does not exist."). Not tested: decks take two weeks to expire.
- Deck creation fails (after retries): log ERROR, exit 2.

Out of scope: multiple decks, jokers in the game, UI, resuming a game, async.
