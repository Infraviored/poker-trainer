"""python3 -m trainer.test_coach : plays many hands through the API and checks the live verdict."""
import json
import random

from .coach import estimate_equity
from .cards import card
from .server import App

rng = random.Random(1)
aa = estimate_equity([card("As"), card("Ah")], [], [(1.0, False, False)], rng, n=2000)
assert 0.82 < aa < 0.88, aa
app = App(":memory:")
seen = set()
for _ in range(400):
    g = app.game
    while not g.over:
        legal = g.legal_actions(g.seats[0])
        kind = rng.choice(["fold", "call", "call", "raise"])
        st = app.act(kind, legal["max_raise_to"] if rng.random() < 0.05 else legal["min_raise_to"])
        c = st["coach"]
        assert c and c["why"] and c["verdict"] in ("ok", "note", "minor", "major"), c
        assert "cards" not in json.dumps(c)
        seen.add((c["street"], c["verdict"]))
    assert all(d["simple"] for d in app.last_review["decisions"])
    assert app.next_hand()["coach"] is None or app.game.over
app.stats()
print("ok", len(seen), "street/verdict combinations")
