#!/usr/bin/env bash
# Spike: verify SPEC.md section 5.1 assumptions (A1-A3) against the live API
# and compare with what the docs page shows.
# Saves raw responses to tests/fixtures/ for use in SDK tests.
# Requires: curl, jq
set -euo pipefail

BASE="https://deckofcardsapi.com/api"
OUT="tests/fixtures"
mkdir -p "$OUT"

get() {  # get <name> <path> -> saves body, prints HTTP status
  local name=$1 path=$2
  local status
  status=$(curl -s -o "$OUT/$name.json" -w "%{http_code}" "$BASE$path")
  echo "  [$status] $path -> $OUT/$name.json"
}

DOCS=$(curl -s https://deckofcardsapi.com/)

echo "== Setup: known 3-card deck so card codes are predictable =="
get new_deck_full    "/deck/new/shuffle/?deck_count=1"
get new_deck_partial "/deck/new/shuffle/?cards=AS,2S,3S"
DECK=$(jq -r .deck_id "$OUT/new_deck_partial.json")
echo "  deck_id=$DECK"
get draw "/deck/$DECK/draw/?count=3"

echo
echo "== A1: pile order. Add AS, then 2S, then 3S one at a time (AS is the bottom) =="
get pile_add_1 "/deck/$DECK/pile/discard/add/?cards=AS"
get pile_add_2 "/deck/$DECK/pile/discard/add/?cards=2S"
get pile_add_3 "/deck/$DECK/pile/discard/add/?cards=3S"
get pile_list  "/deck/$DECK/pile/discard/list/"
get pile_draw_top    "/deck/$DECK/pile/discard/draw/?count=1"
get pile_draw_bottom "/deck/$DECK/pile/discard/draw/bottom/?count=1"

LIST_ORDER=$(jq -r '[.piles.discard.cards[].code] | join(",")' "$OUT/pile_list.json")
TOP=$(jq -r '.cards[0].code' "$OUT/pile_draw_top.json")
BOTTOM=$(jq -r '.cards[0].code' "$OUT/pile_draw_bottom.json")
echo "  list order: zgghhlfolklkxzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzdxdzdzeezzzuu eeerrrrrr6iiiiiiiiiiiiiiiiiiiiiizzzzzzzzzzzzzzzzzezzzzzuuexzoooe $LIST_ORDER (expected AS,2S,3S)"
echo "  top draw:    $TOP (expected 3S)"
echo "  bottom draw: $BOTTOM (expected AS)"
if [[ "$LIST_ORDER" == "AS,2S,3S" && "$TOP" == "3S" && "$BOTTOM" == "AS" ]]; then
  echo "  A1 CONFIRMED: pile list is bottom -> top"
else
  echo "  A1 NOT CONFIRMED: inspect fixtures before building the Pile model"
fi

echo
echo "== A2: type and presence of 'remaining' =="
for f in new_deck_full draw pile_add_3 pile_list pile_draw_top; do
  printf "  %-16s top-level: %-7s pile: %s\n" "$f" \
    "$(jq -r '.remaining | type' "$OUT/$f.json")" \
    "$(jq -r '(.piles.discard.remaining // null) | type' "$OUT/$f.json")"
done
echo "  pile draw top-level keys: $(jq -c 'keys' "$OUT/pile_draw_top.json")"
echo "  docs: quoted \"remaining\": \"N\" occurrences: $(grep -oE '"remaining": *"[0-9]+"' <<<"$DOCS" | wc -l)"
echo "  docs: numeric \"remaining\": N  occurrences: $(grep -oE '"remaining": *[0-9]+' <<<"$DOCS" | wc -l)"

echo
echo "== A3: failure responses =="
get error_invalid_deck "/deck/not-a-real-deck/draw/?count=1"
get error_overdraw     "/deck/$DECK/draw/?count=5"
for f in error_invalid_deck error_overdraw; do
  echo "  $f: $(jq -c '{success,error}' "$OUT/$f.json" 2>/dev/null || echo '(not JSON)')"
done
for term in '"success": false' 'error' '404'; do
  echo "  docs mentions of '$term': $(grep -oiF "$term" <<<"$DOCS" | wc -l)"
done

echo
echo "Done. Fixtures in $OUT/"