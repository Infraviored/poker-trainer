"""python3 -m trainer.test_coach : plays many hands through the API and checks the live verdict."""
import json
import random

from .coach import _connects, _effective_pot, estimate_equity, postflop, preflop
from .cards import card
from .server import App

rng = random.Random(1)
aa = estimate_equity([card("As"), card("Ah")], [], [(1.0, False, False)], rng, n=2000)
assert 0.82 < aa < 0.88, aa

# short-stack facing covering shove: uncallable excess must not inflate pot odds
actions_shove = [
    {"street": "flop", "seat": 1, "type": "bet", "amount": 5000, "forced": False},
]
d_shove = {
    "n_action": len(actions_shove), "street": "flop",
    "board": [card("Ks"), card("8d"), card("2c")],
    "pot": 6000, "to_call": 1000, "stack": 1000, "street_invested": 0,
    "villains": [{"seat": 1}], "legal": {"raise": False},
}
assert _effective_pot(d_shove, actions_shove) == 2000
out_pf = preflop("AKo", {**d_shove, "street": "preflop"}, "call", "call", "vs_open", 0, 100,
                 actions=[{"street": "preflop", "seat": 1, "type": "raise", "amount": 5000, "forced": False}])
assert dict(out_pf["facts"])["Nötige Gewinnchance"] == "33%", out_pf["facts"]
out_shove = postflop([card("7h"), card("4h")], d_shove, "call", actions_shove, 100)
assert dict(out_shove["facts"])["Nötig zum Mitgehen"] == "33%", out_shove["facts"]

# multiway side pot: villain A all-in for 500, villain B shoves 5000, hero has 1000
actions_side = [
    {"street": "flop", "seat": 1, "type": "bet", "amount": 500, "forced": False},
    {"street": "flop", "seat": 2, "type": "raise", "amount": 5000, "forced": False},
]
d_side = {
    "n_action": len(actions_side), "street": "flop",
    "board": [card("Ks"), card("8d"), card("2c")],
    "pot": 5550, "to_call": 1000, "stack": 1000, "street_invested": 0,
    "villains": [{"seat": 1}, {"seat": 2}], "legal": {"raise": False},
}
assert _effective_pot(d_side, actions_side) == 1550

# illegal raise: calling with a strong hand facing an all-in must not suggest Raise
d_no_raise = {
    "n_action": 0, "street": "flop",
    "board": [card("As"), card("Ah"), card("2c")],
    "pot": 2000, "to_call": 1000, "stack": 1000, "street_invested": 0,
    "villains": [{"seat": 1}], "legal": {"raise": False},
}
out_no_raise = postflop([card("Ad"), card("Ac")], d_no_raise, "call", [], 100)
assert out_no_raise["verdict"] == "ok" and out_no_raise["best"] is None, out_no_raise

# 4-straight turn board must not count as connected for air
assert not _connects([card("Kc"), card("2h")], [card("5c"), card("6d"), card("7h"), card("8s")])

# short-stack preflop open-shove should not be flagged as unusual sizing
out_jam = preflop("AA", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 1200,
                         "street_invested": 0, "to": 1200}, "raise", "raise", "rfi", 0, 100)
assert out_jam["verdict"] == "ok", out_jam

early = preflop("66", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 10000, "street_invested": 0,
                       "villains": [{}] * 7}, "fold", "raise", "rfi", 0, 100)
assert early["verdict"] == "minor" and "Sechsen" in " ".join(early["explain"]), early
assert preflop("AA", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 10000, "street_invested": 0},
               "fold", "raise", "rfi", 0, 100)["verdict"] == "major"

raised = [{"street": "preflop", "seat": 1, "type": "raise", "amount": 250, "forced": False}]
bb_call = {"street": "preflop", "n_action": 1, "pot": 400, "to_call": 150, "stack": 9900, "street_invested": 100, "villains": [{"seat": 1}]}
a5 = preflop("A5o", bb_call, "call", "fold", "vs_open", 0, 100, actions=raised)
assert a5["verdict"] == "note" and "27%" in a5["why"], a5
assert preflop("72o", bb_call, "call", "fold", "vs_open", 0, 100, actions=raised)["verdict"] == "major"

app = App(":memory:")
seen = set()
for _ in range(400):
    g = app.game
    while not g.over:
        legal = g.legal_actions(g.seats[0])
        kind = rng.choice(["fold", "call", "call", "raise"])
        st = app.act(kind, legal["max_raise_to"] if rng.random() < 0.05 else legal["min_raise_to"])
        c = st["coach"]
        assert c and c["why"] and c["explain"] and c["verdict"] in ("ok", "note", "minor", "major"), c
        assert "cards" not in json.dumps(c)
        seen.add((c["street"], c["verdict"]))
    assert all(d["simple"] for d in app.last_review["decisions"])
    assert app.next_hand()["coach"] is None or app.game.over
app.stats()
print("ok", len(seen), "street/verdict combinations")
