"""Live smoke test: call every SDK method against the real API and print what comes back.

Not part of pytest (it needs the network). Run with:  python scripts/smoke_sdk.py
"""

from deckofcards import DeckApiError, DeckOfCardsClient


def check(label: str, ok: bool, detail: object = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  {detail}")


with DeckOfCardsClient() as api:
    print("== Deck ==")
    deck = api.new_deck()
    check("new_deck gives 52 shuffled cards", deck.remaining == 52 and deck.shuffled is True, deck)

    # Unshuffled partial deck: the first card listed is the top card.
    known = api.new_partial_deck(["KH", "0S", "AD"], shuffle=False)
    drawn = api.draw(known.deck_id, count=1)
    check("unshuffled partial deck draws KH first", drawn.cards[0].code == "KH", drawn.cards[0])
    check("KH is a King", drawn.cards[0].is_king)

    print("== Piles ==")
    api.add_to_pile(known.deck_id, "test", [drawn.cards[0]])
    for card in api.draw(known.deck_id, count=2).cards:
        api.add_to_pile(known.deck_id, "test", [card])
    pile = api.list_pile(known.deck_id, "test")
    check("pile has 3 cards", pile.remaining == 3, pile.remaining)
    check("bottom is the first card added (KH)", pile.bottom is not None and pile.bottom.code == "KH")
    check("top is the last card added (AD)", pile.top is not None and pile.top.code == "AD")
    check("ten has rank 10", any(c.rank == "10" for c in pile.cards or ()))

    top = api.draw_from_pile(known.deck_id, "test", position="top")
    check("draw_from_pile top gives AD", top.cards[0].code == "AD", top.cards[0])
    api.shuffle_pile(known.deck_id, "test")
    returned = api.return_cards(known.deck_id, pile="test")
    check("return_cards: shuffled is None (not in response)", returned.shuffled is None, returned)
    check("shuffle", api.shuffle(known.deck_id).shuffled is True)

    print("== Errors ==")
    try:
        api.draw(known.deck_id, count=99)
        check("overdraw raises DeckApiError", False)
    except DeckApiError as e:
        check("overdraw raises DeckApiError (HTTP 200)", e.status_code == 200, e.message)
    try:
        api.draw("not-a-real-deck")
        check("invalid deck raises DeckApiError", False)
    except DeckApiError as e:
        check("invalid deck raises DeckApiError (HTTP 404)", e.status_code == 404, e.message)

    print("== Other ==")
    check("card_back_url", api.card_back_url().endswith("/static/img/back.png"), api.card_back_url())