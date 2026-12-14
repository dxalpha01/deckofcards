# deckofcards

A python SDK for the deckofcards API with cmd line game built on it. The game draws every card from a shuffled deck one at a time, discards them face down, and starts a new pile every time a King turns up. Every step is logged, and at the end it reports the top card, bottom card and size of each pile, then checks that report against what the API actually holds.

I built this with an AI assistant. The prompts I used, what came back and what I changed are in PROMPTS.md. The reasoning behind each design choice is in DECISIONS.md, and the full requirements are in SPEC.md.

The assessment criterias and where they are met

1. Built an SDK for the API with python client covering every endpoint and tested against real captured responses in src/deckofcards/
2. Get a new shuffled pack of cards with create_deck() asks the SDK for one shuffled 52-card deck, no jokers in src/apppiles/engine.py
3. Take cards from the top of the pack one by one: making One API call per card, no batching in src/apppiles/engine.py
4. Discard in another pile one by one, face down: One pile call per card; "face down" is tracked by the app because the API has no such concept in engine.py
5. If the card is a King, start a new discard pile, King first which indicates A King always starts a new pile as its bottom card (unless it's the very first card, which starts pile-1) in engine.py
6. Log each transaction, every event is written to a JSON Lines file and printed to the console in src/apppiles/ledger.py
7. Report top, bottom and count for each pile, the report table (or JSON) read back from the API at the end of the game in src/apppiles/report.py
8. What makes it stand out
   Reconciliation. The app keeps its own log of what it did, then reads every pile back from the API and compares the two. If they disagree, the run fails with exit code 1.
   Repeatable offline mode. --offline --seed N gives the same game every time, with no network. Handy for demos and for debugging.
   A live test with an exact expected result, made possible by the spike finding about unshuffled decks.
   Honest logging. A pile is only recorded once the API confirms the card landed on it, so the log never describes something that didn't happen.
9. Every prompt is in PROMPTS.md

Quick start

You need Python 3.12 or newer. The commands below are for Linux, macOS or WSL.

git clone <repo-url>
cd deckofcards
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

Play a game
apppiles play
python -m apppiles play works too.

How to play
There's nothing to do once it starts: the game plays itself and shows you each move.

The rules

A new shuffled deck of 52 cards is created.
Cards are drawn from the top, one at a time.
Each card is placed face down on the current discard pile.
When a King is drawn, it starts a new pile and becomes that pile's bottom card. The cards that follow go on top of it until the next King.
The first card drawn always starts pile-1, even if it's a King.
The game ends when the deck is empty.

Because a deck has four Kings, you always end up with 5 piles, or 4 if the very first card is a King. Every pile after the first has a King at the bottom.

Commands
apppiles play Plays one game against the live API
apppiles play --step
apppiles play --json Prints the final report as JSON (event lines go to stderr, so stdout is pure JSON)
apppiles play --log-dir DIR Writes the log somewhere other than ./logs
apppiles play --offline --seed 42 Plays with an in-memory deck, no network. The same seed always gives the same game
apppiles play --offline --seed 42 Plays with an in-memory deck, no network. The same seed always gives the same game

what to expect
Each move is printed as it happens, for example:
#004 DRAWN KH (deck: 48 left)
#005 PILE pile-2 started (king)
#006 DISCARDED KH → pile-2 [face down] (pile-2: 1 card)

At the end you get the report. This is an example of the format; your piles will differ every game:
Pile Cards Bottom Top
pile-1 23 10 of Hearts 8 of Clubs
pile-2 15 King of Clubs 6 of Diamonds
pile-3 2 King of Spades 5 of Diamonds
pile-4 10 King of Diamonds 10 of Spades
pile-5 2 King of Hearts 6 of Hearts
Total 52 Piles: 5 Reconciliation: PASSED
exit: 0

Exit codes
0 Game finished and reconciliation passed
1 Reconciliation failed: the API's piles don't match the log
2 API or network error (also used by argparse for bad arguments, which prints usage first)
3 Unexpected error, i.e. a bug. The traceback goes to stderr

The game log

Every game writes logs/game-<game_id>.jsonl, one JSON object per line. Each line has a sequence number, UTC timestamp, game ID, deck ID and event type. To see a summary of a game:
jq -s 'group_by(.event) | map({(.[0].event): length}) | add' logs/game-<game_id>.jsonl
A complete game shows 52 CARD_DRAWN, 52 CARD_DISCARDED and 4 or 5 PILE_STARTED. The last line is always RECONCILIATION.

The project layout
src/deckofcards/ The SDK. Knows nothing about the game.
client.py DeckOfCardsClient: one method per API endpoint
models.py Card, Deck, Pile, DrawResult (immutable)
errors.py DeckError, DeckApiError, DeckConnectionError
src/apppiles/ The game.
engine.py The game rules. No network, no printing.
fake.py In-memory deck used for tests and --offline
adapter.py Connects the engine to the SDK
ledger.py Writes and prints the event log
report.py Report and reconciliation
cli.py The apppiles command
tests/
fixtures/ Real API responses captured by spike.sh
test_sdk.py SDK tests against the fixtures
test_engine.py Game rule tests against the fake deck
test_app.py Ledger, report, reconciliation and CLI tests
test_live.py One real game against the live API (opt-in)
scripts/smoke_sdk.py Calls every SDK method against the live API
spike.sh Checks the API's real behaviour and saves the fixtures
SPEC.md Requirements
DECISIONS.md Design decisions and the alternatives considered
PROMPTS.md Every AI prompt, verbatim, with my review notes

Using the SDK

from deckofcards import DeckApiError, DeckOfCardsClient

with DeckOfCardsClient() as api:
deck = api.new_deck() # shuffled, 52 cards
card = api.draw(deck.deck_id).cards[0]
api.add_to_pile(deck.deck_id, "discard", [card])

    pile = api.list_pile(deck.deck_id, "discard")
    print(pile.remaining, pile.bottom, pile.top)

    try:
        api.draw(deck.deck_id, count=99)
    except DeckApiError as e:
        print(e.status_code, e.message)         # 200, "Not enough cards remaining ..."

What the SDK handles for you:
Every response is checked for success, whatever the HTTP status. The API returns HTTP 200 when you draw more cards than are left, so the status code alone isn't enough.
Counts are always int, and fields some endpoints leave out are optional.
Tens are rank "10", even though the API's card code uses 0 (e.g. 0S).
pile.top and pile.bottom come from the pile's real order (bottom → top), which I verified against the live API.
Safe retries only. Creating a deck and listing a pile are retried (3 attempts, with backoff). Draws and pile adds are never retried: if a draw times out it may already have happened on the server, and retrying would lose a card.
Input is checked before anything is sent: card codes, counts and pile names.
The only runtime dependency is httpx.

How I approached it
Spec first. I wrote down the rules, the edge cases and how each would be tested before any code existed, so every prompt could point at the spec instead of re-explaining it.
Checked the API myself. spike.sh calls the real API and compares it with the docs. It found three places where the two disagree (below), and those findings went into the spec before the SDK was written.
Built in layers, reviewing each one. SDK first, then the game rules on their own, then the wiring to the real API. I reviewed each layer before moving on, and checked every claim the AI made by re-running it myself.
Broke the code on purpose to make sure the tests notice. For example, making Queens start piles instead of Kings still gives 5 piles, so a test that only counted piles would miss it. Mine failed, because they check which card is at the bottom of each pile.
Independent review. A fresh AI session reviewed the code against the spec, so the same session wasn't marking its own work.

What the spike found
Pile list counts are strings ("42") Counts are numbers everywhere
Pile draws include a top-level remaining They don't
Return responses include shuffled They don't
(errors not documented) Invalid deck: HTTP 404 + success: false. Overdraw: HTTP 200 + success: false
Where the docs and the live API disagree, the captured responses win. The SDK tests run against those real responses, not the documented examples.

Testing
pytest -q # everything except the live test (no network)
mypy --strict src tests # type check
pytest -m live # one real game against the live API
python scripts/smoke_sdk.py # every SDK method against the live API
./spike.sh # re-check the API and refresh the fixtures (needs curl and jq)

SDK tests replay real responses captured by spike.sh, so they're fast, need no network and still work if the API is down.
Game rule tests run against the in-memory deck with fixed card orders for the edge cases (King first, two Kings in a row, King last, no Kings) and 100 seeded random games that must all satisfy the rule consequences in the spec.
The live test uses an unshuffled deck in a known order (KH, 0S, 2C, KS, KD, AD, 3H). The spike showed unshuffled decks draw in the order listed, so even against the real API the result is predictable and the test checks it exactly.
