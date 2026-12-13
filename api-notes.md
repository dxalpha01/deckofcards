- Ten has the code 0, not 10
- Pile cards do not include the image objects
- Decks expire after two weeks with no activity

Before writing code I checked the API's real behaviour against its docs. Two of my assumptions turned out wrong, so I fixed the spec before any code depended on them. The responses I captured became the test data, so the tests run against what the API actually does rather than what the docs claim.

I also ran a quick test with spike.sh that makes a tiny 3-card deck with the Ace, 2 and 3 of Spades, so you know exactly which cards are involved. Then it::

Draws the cards and saves what the API sends back.
Puts them on a pile in a known order (Ace first, so the Ace is on the bottom), lists the pile, then takes one card off the top and one off the bottom. This shows which end of the list is the top.
Records how numbers come back, such as the card count remaining: as a number like 3 or as text like "3".
Breaks things on purpose, with a deck ID that doesn't exist and a request for more cards than are left, to see what errors look like.

Shuffle the Cards: https://deckofcardsapi.com/api/deck/new/shuffle/?deck_count=1
Add deck_count as a GET or POST parameter to define the number of Decks you want to use. Blackjack typically uses 6 decks. The default is 1.

Response:
{
"success": true,
"deck_id": "3p40paa87x90",
"shuffled": true,
"remaining": 52
}

Draw a Card: https://deckofcardsapi.com/api/deck/<<deck_id>>/draw/?count=2
The count variable defines how many cards to draw from the deck. Be sure to replace deck_id with a valid deck_id. We use the deck_id as an identifier so we know who is playing with what deck. After two weeks, if no actions have been made on the deck then we throw it away.
TIP: replace <<deck_id>> with "new" to create a shuffled deck and draw cards from that deck in the same request.

Response:
{
"success": true,
"deck_id": "kxozasf3edqu",
"cards": [
{
"code": "6H",
"image": "https://deckofcardsapi.com/static/img/6H.png",
"images": {
"svg": "https://deckofcardsapi.com/static/img/6H.svg",
"png": "https://deckofcardsapi.com/static/img/6H.png"
},
"value": "6",
"suit": "HEARTS"
},
{
"code": "5S",
"image": "https://deckofcardsapi.com/static/img/5S.png",
"images": {
"svg": "https://deckofcardsapi.com/static/img/5S.svg",
"png": "https://deckofcardsapi.com/static/img/5S.png"
},
"value": "5",
"suit": "SPADES"
}
],
"remaining": 50
}

Reshuffle the Cards: https://deckofcardsapi.com/api/deck/<<deck_id>>/shuffle/
https://deckofcardsapi.com/api/deck/<<deck_id>>/shuffle/?remaining=true

Don't throw away a deck when all you want to do is shuffle. Include the deck_id on your call to shuffle your cards. Don't worry about reminding us how many decks you are playing with. Adding the remaining=true parameter will only shuffle those cards remaining in the main stack, leaving any piles or drawn cards alone.

Response:
{
"success": true,
"deck_id": "3p40paa87x90",
"shuffled": true,
"remaining": 52
}

A Brand New Deck: https://deckofcardsapi.com/api/deck/new/
Open a brand new deck of cards.
A-spades, 2-spades, 3-spades... followed by diamonds, clubs, then hearts.

Hot Tip: Add jokers_enabled=true as a GET or POST parameter to your request to include two Jokers in the deck.

Response:

{
"success": true,
"deck_id": "3p40paa87x90",
"shuffled": false,
"remaining": 52
}

A Partial Deck: https://deckofcardsapi.com/api/deck/new/shuffle/?cards=AS,2S,KS,AD,2D,KD,AC,2C,KC,AH,2H,KH
If you want to use a partial deck, then you can pass the card codes you want to use using the cards parameter. Separate the card codes with commas, and each card code is a just a two character case-insensitive string:

The value, one of A (for an ace), 2, 3, 4, 5, 6, 7, 8, 9, 0 (for a ten), J (jack), Q (queen), or K (king);
The suit, one of S (Spades), D (Diamonds), C (Clubs), or H (Hearts).
In this example, we are asking for a deck consisting of all the aces, twos, and kings.

Response:
{
"success": true,
"deck_id": "3p40paa87x90",
"shuffled": true,
"remaining": 12
}

Adding to Piles: https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/add/?cards=AS,2S
Piles can be used for discarding, players hands, or whatever else. Piles are created on the fly, just give a pile a name and add a drawn card to the pile. If the pile didn't exist before, it does now. After a card has been drawn from the deck it can be moved from pile to pile.

Note: This will not work with multiple decks.

Response:  
{
"success": true,
"deck_id": "3p40paa87x90",
"remaining": 12,
"piles": {
"discard": {
"remaining": 2
}
}
}

Shuffle Piles: https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/shuffle/
Note: This will not work with multiple decks.

Response:  
{
"success": true,
"deck_id": "3p40paa87x90",
"remaining": 12,
"piles": {
"discard": {
"remaining": 2
}
}
}

Listing Cards in Piles: https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/list/
Note: This will not work with multiple decks.

Response:
{
"success": true,
"deck_id": "d5x0uw65g416",
"remaining": "42",
"piles": {
"player1": {
"remaining": "3"
},
"player2": {
"cards": [
{
"image": "https://deckofcardsapi.com/static/img/KH.png",
"value": "KING",
"suit": "HEARTS",
"code": "KH"
},
{
"image": "https://deckofcardsapi.com/static/img/8C.png",
"value": "8",
"suit": "CLUBS",
"code": "8C"
}
],
"remaining": "2"
}
},
}

Drawing from Piles

https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/draw/?cards=AS
https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/draw/?count=2
https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/draw/bottom/
https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/draw/random/  
Specify the cards that you want to draw from the pile. The default is to just draw off the top of the pile (it's a stack). Add /bottom/ to the URL to draw from the bottom or /random/ to draw random cards - both of these also accept the count parameter.

Response:  
{
"success": true,
"deck_id": "3p40paa87x90",
"remaining": 12,
"piles": {
"discard": {
"remaining": 1
}
},
"cards": [
{
"image": "https://deckofcardsapi.com/static/img/AS.png",
"value": "ACE",
"suit": "SPADES",
"code": "AS"
}
]
}

Returning cards to the deck:  
https://deckofcardsapi.com/api/deck/<<deck_id>>/return/
https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/return/
https://deckofcardsapi.com/api/deck/<<deck_id>>/return/?cards=AS,2S
https://deckofcardsapi.com/api/deck/<<deck_id>>/pile/<<pile_name>>/return/?cards=AS,2S  
Use this call to return cards which have been drawn or cards from a pile back to the main deck to re-use. Both versions can take the cards parameter for a list of cards to return (if valid).

Response:  
{
"success": true,
"deck_id": "3p40paa87x90",
"shuffled": true,
"remaining": 52
"piles": {
"discard": {
"remaining": 0
}
}
}

Back of Card Image:

https://deckofcardsapi.com/static/img/back.png copy
