Game rules

Setup - Create a new shuffled deck: one standard 52-card deck, no jokers.
No discard pile exists yet. Piles are created lazily, when their first card is placed.
Turn (repeat until the deck is empty) 1. Draw exactly one card from the top of the deck. 2. Decide where it goes: - If no pile exists yet, start pile-1 with this card. - Else if the card is a King, start a new pile pile-(n+1) with the King as its first (bottom) card. - Otherwise, place the card on the current (most recently started) pile. 3. Place the card face down on that pile — exactly one card per pile operation.

End of game
The game ends when the deck reports remaining = 0. The app then produces the report and runs reconciliation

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
Method: new_partial_deck(cards, shuffle=True) Endpoint: /deck/new/shuffle/?cards=…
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
Deck: deck_id, remaining: int, shuffled: bool.
Pile: name, remaining: int, cards: list[Card] | None; properties top, bottom.
DrawResult: deck_id, cards: list[Card], remaining: int | None (absent on pile draws).

Behaviour -
Counts are returned as int. The SDK still converts them to int defensively, because the docs' pile list example shows strings. Fields that some endpoints leave out, such as remaining on pile draws, are optional in the models.
Every response is checked for success, whatever its HTTP status. success: false raises DeckApiError with the API's error message and the status code.
Network failures and responses that aren't JSON raise DeckConnectionError.
Configurable base_url and timeout (default 10 s); an httpx.Client can be injected for testing. Python version 3.12
Retries (up to 3, exponential backoff) apply only to new_deck, new_partial_deck and list_pile. draw, add_to_pile, draw_from_pile, return_cards and both shuffles are never retried: a draw that times out may already have happened on the server, and retrying would lose a card.
Input validation before any request: count >= 1, valid card code format, non-empty pile name.
Runtime dependency is httpx only. Full type hints throughout.

Verified API behaviour (spike.sh fixtures in tests/fixtures/)

- Pile lists are ordered bottom → top: the last card in the list is the top card.
- remaining is a number in every live response. The docs' pile list example shows strings.
- Pile-draw responses have no top-level remaining (keys: cards, deck_id, piles, success).
- Two failure modes: invalid deck → HTTP 404 + success: false; overdraw → HTTP 200 + success: false. Error behaviour is not documented.
- Where captured fixtures and the docs disagree, the fixtures are the source of truth.

Application specification (apppiles package)
Command line : apppiles play [--json] [--log-dir DIR] [--offline --seed N]

Option Effect
(none) Plays one game against the live API; human-readable console output.
--json Prints the final report as JSON (for scripts/CI).
The shape of the --json output: --json output: {"piles": [{"name", "count", "bottom", "top"}], "total_cards", "total_piles", "reconciliation": {"status", "mismatches"}}
--log-dir Where ledger files go (default ./logs).
--offline --seed N Uses the in-memory fake deck shuffled with seed N. Repeatable demo with no network. The fake deck uses the ID offline-<seed>.

Exit codes: 0 success · 1 reconciliation failed · 2 API or network error.

Transaction log (ledger) - Written to logs/game-<game_id>.jsonl, one JSON object per line, and echoed to the console in readable form. Every line has: seq (1, 2, 3… no gaps), ts (UTC ISO 8601), game_id, deck_id (null until the deck is created), event.

Event Extra fields
GAME_STARTED mode (live / offline)
DECK_CREATED remaining, shuffled
CARD_DRAWN card, deck_remaining
PILE_STARTED pile, reason (first_card / king)
CARD_DISCARDED card, pile, pile_size, face_down: true
GAME_COMPLETED total_piles, total_cards
RECONCILIATION status (passed / failed / not run), mismatches
ERROR error_type, message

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
- list_pile fails during the report: retried by the SDK; if it still fails, report from the ledger, mark reconciliation as not run, exit 2.
- An expired deck is expected to return the same error as an invalid one ("Deck ID does not exist."). Not tested: decks take two weeks to expire.
- Deck creation fails (after retries): log ERROR, exit 2.

Out of scope: multiple decks, jokers in the game, UI, resuming a game, async.

joker codes aren't validated,
