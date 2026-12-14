Prompt 1:

I'm building a Python SDK for the Deck of Cards API. Everything it needs to do is
in SPEC.md, mainly the "Verified API behaviour" and "SDK specification" sections.
The JSON files in tests/fixtures/ are real responses I captured, so if they
disagree with the API docs, go with the fixtures.

Please write the SDK in src/deckofcards/ and tests in tests/test_sdk.py.

A few things I care about:

- Check `success` on every response. An overdraw comes back as HTTP 200 with
  success: false, so the status code isn't enough.
- Only retry new_deck, new_partial_deck and list_pile. Never retry a draw or a
  pile add, because if it timed out it might have worked on the server and
  we'd lose a card.
- Keep it simple: httpx only, dataclasses for the models, no game logic.
- For tests, use httpx.MockTransport with my fixture files so nothing hits
  the network. Make the retry delay configurable so the tests don't sleep.

Each part of the spec should have a test, including both error fixtures.

If anything in the spec is unclear, tell me what you assumed rather than
guessing quietly.

1b:
I've re-run spike.sh, which now also captures shuffle, shuffle_pile, return_cards,
a ten, jokers and an unshuffled partial deck. I've updated SPEC.md to match.

Changes please:

- The tests hard-code deck IDs from my old fixtures, so they broke when I re-ran
  the spike. Read the deck ID from the fixture instead.
- Replace the inline payloads (SHUFFLE_BODY, SHUFFLE_PILE_BODY, RETURN_BODY, TEN)
  and the joker test with the new fixtures.
- Retries: 3 attempts in total, not 4 (see the updated spec).
- Valid JSON with missing fields should raise DeckApiError, not DeckConnectionError.

Tell me if any of the new fixtures contradict something in the SDK.

2a
The SDK is done and tested. Now I want the game itself, described in the
"Game rules" section of SPEC.md. Please don't change the SDK.

I'd like to do this in two steps so I can review the logic before anything
talks to the real API. This step is just the game logic in src/apppiles/:

- engine.py: plays the game. It shouldn't call the SDK directly. It should
  work against a small interface (create a deck, draw one card, add to a pile,
  list a pile) so I can swap in a fake.
- fake.py: an in-memory version of that interface. I want to be able to give
  it a fixed card order for specific scenarios, or a seed for a random shuffle.
- The engine should report each event (the ledger events in the spec) through
  a callback, not print or write files.

Tests I want:

- first card is a King
- two Kings in a row
- King as the last card
- a deck with no Kings
- 100 random seeded games that all pass the "Rule consequences" checks
- the events come out in the right order, with no gaps in seq

Stop after this step so I can look at it. Same as before: if anything is
unclear, tell me what you assumed.

2b
I've reviewed the game logic and I'm happy with it. I broke the King rule myself
to check the tests catch it, and they do. I've added your assumptions 3 to 6 to
the spec (ERROR has last_good_seq, PILE_STARTED only after a successful add,
pile_size from the engine's own count, the remaining check).

Now let's connect it to the real API:

- adapter.py: the real DeckTable, using the SDK.
- ledger.py: writes events to logs/game-<game_id>.jsonl and prints the console
  lines shown in the spec.
- report.py: the end-of-game report and the reconciliation check from the spec.
- cli.py: the `apppiles play` command with the options and exit codes in the
  spec. Use argparse, and add the command to pyproject.toml.

If a draw or discard fails mid-game, don't retry. Log the error, show what we
have so far, and exit with 2.

Tests for: reconciliation catching a mismatch, offline mode giving the same
result twice with the same seed, the --json output, and an API error mid-game.

One more test, marked so it only runs when I ask for it (it needs the network):
play a real game using an unshuffled partial deck in a known order, with a King
first, and check the result matches exactly. The spike showed unshuffled decks
draw in the order listed, so the outcome is predictable even against the live API.

Same as before: tell me what you assumed.

Looks good. One change: an unexpected exception currently exits with 1, which
looks the same as a failed reconciliation. Please catch anything unexpected in
the CLI, print the traceback to stderr, and exit with 3. I'll leave argparse's
usage errors on 2 and document that they print usage first.

Add a --step option to apppiles play that waits for Enter after each discard. Only change cli.py and add a test.
