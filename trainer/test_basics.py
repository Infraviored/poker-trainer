"""The highlighted memory rule never contradicts the verdict.

    python3 -m trainer.test_basics
"""
import random
from collections import Counter

from . import basics, ranges
from .game import POS_NAMES
from .server import App

SAYS = {"r1": "raise", "r2": "raise", "r3": "raise", "r4": "fold"}
SPOTS = (("rfi", None, 0), ("limped", None, 1), ("vs_open", "UTG", 0), ("vs_open", "BTN", 0),
         ("vs_3bet", "CO", 0), ("vs_4bet+", "CO", 0))
for n in range(2, 9):
    for pos in POS_NAMES[n]:
        for sit, opener, limpers in SPOTS:
            for hand in ranges.ALL_CLASSES:
                rec, _ = ranges.recommend(hand, ranges.chart_position(pos, n), sit, opener, limpers)
                r = basics.preflop(hand, pos, n, sit, opener, limpers, rec)
                assert (r["hit"] is None) != (r["note"] is None), (n, pos, sit, hand, r)
                if r["hit"] == "vs":
                    strong = hand[:2] == "AK" or (len(hand) == 2 and hand[0] in "JQKA")
                    assert strong == (rec != "fold"), (n, pos, sit, hand, rec)
                elif r["hit"]:
                    assert SAYS[r["hit"]] == rec, (n, pos, sit, hand, rec, r)
assert basics.preflop("AKo", "MP", 8, "rfi", None, 0, "raise")["seat"] == "Mitte (MP)"
assert basics.preflop("72o", "UTG", 6, "rfi", None, 0, "fold")["seat"] == "Mitte (UTG)"
assert basics.preflop("72o", "SB", 8, "rfi", None, 0, "fold")["seat"] == "Spät (SB)"
assert basics.preflop("A8o", "BTN", 8, "rfi", None, 0, "raise")["hit"] == "r3"

# real hands: every decision carries the block, and a highlighted move is one the verdict does not reject
app, rng = App(":memory:"), random.Random(5)
app.rng.seed(5)
seen = Counter()
for _ in range(500):
    g = app.game
    while not g.over:
        legal = g.legal_actions(g.seats[0])
        kind = rng.choice(["fold", "call", "call", "raise"])
        c = app.act(kind, legal["min_raise_to"] or 0)["coach"]
        r = c["rules"]
        assert r["seat"] and (r["hit"] or r["note"]), c
        if r["hit"] in ("bet", "nothing"):
            move = "Erhöhen" if r["hit"] == "bet" else None
            if r["hit"] == "bet":
                assert c.get("best") not in ("Passen", "Checken", "Mitgehen"), c
            else:
                assert c.get("best") not in ("Erhöhen", "halben bis ganzen Pot setzen", "Mitgehen"), c
        if c["street"] != "preflop":
            seen[r["hit"] or "exception"] += 1
    for s in app.game.seats[1:]:
        if s.stack == 0:
            app.seat_player(s.idx)
    app.next_hand()
assert app.db.all_raw()[0][2]["decisions"][0]["simple"]["rules"]
print("ok memory rules; after the flop:", dict(seen))
