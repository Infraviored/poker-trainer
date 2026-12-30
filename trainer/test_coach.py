"""python3 -m trainer.test_coach : plays many hands through the API and checks the live verdict."""
import json
import random
import tempfile

from .coach import _connects, _effective_pot, _why_move, estimate_equity, postflop, preflop
from .cards import card, hand_words, num
from .server import App, dispatch
from .walk import analyze, localize, replay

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
assert dict(out_pf["facts"])["Nötige Gewinnchance"] == "33 %", out_pf["facts"]
out_shove = postflop([card("7h"), card("4h")], d_shove, "call", actions_shove, 100)
assert dict(out_shove["facts"])["Nötig zum Mitgehen"] == "33 %", out_shove["facts"]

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
assert a5["verdict"] == "note" and "27 %" in a5["why"], a5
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

# every reason has to be true for the rank of the hand: a 3-bet with 98s is not "one of the strongest"
for hand, strongest in (("98s", False), ("A5s", False), ("AA", True), ("AKo", True)):
    why = " ".join(preflop(hand, bb_call, "raise", "raise", "vs_open", 0, 100, actions=raised)["explain"][:1])
    assert ("gehört zu den stärksten" in why) == strongest, (hand, why)
    assert strongest or "keine der stärksten" in why, why
assert "stark genug, um mehr" not in _why_move("call", "vs_open", 150, "TT")
assert "triffst du zu selten" not in _why_move("fold", "vs_4bet+", 150, "TT")
assert "haben deshalb meist Schwächeres" not in _why_move("raise", "limped", 100, "76s")
# a fold against a raise names who raised from where and only hands that really are ahead
open_utg1 = [{"street": "preflop", "type": "raise", "seat": 4, "name": "Solide 5", "forced": False}]
why = _why_move("fold", "vs_open", 300, "KJo", open_utg1, {4: "UTG+1"})
assert "Solide 5 hat aus früher Position (UTG+1) erhöht." in why and "so viel" not in why, why
assert all(h in why for h in ("Paare ab Buben", "Ass-König", "König-Dame", "Ass-Bube")) and "König-Zehn" not in why, why
# folding with slightly more than the needed chance must not claim the price was too high
thin = {**d_shove, "to_call": 1000, "pot": 6000, "n_action": 1}
for hero_cards in (("Ah", "8c"), ("7h", "6h"), ("Ac", "2d"), ("9s", "9h")):
    o = postflop([card(c) for c in hero_cards], thin, "fold", actions_shove, 100)
    f = dict(o["facts"])
    assert not ("Zu teuer" in o["why"] and int(next(v for k, v in f.items() if k.startswith("Gewinnchance"))[:-2].replace("unter ", "")) > int(f["Nötig zum Mitgehen"][:-2])), o

# finished hands: German names (also for records stored with English ones), analysis and replay
last = app.db.all_raw()
for _, rec, rv in last[:60]:
    for s in rec["seats"]:  # as stored by the English version
        s["name"] = "You" if s["is_hero"] else "Fish 9"
        s["hand_name"] = "Two Pair" if s["hand_name"] else None
    for a in rec["actions"]:
        a["name"] = rec["seats"][a["seat"]]["name"]
    loc = localize(rec)
    frames = replay(rec)
    an = analyze(rec, rv)
    text = json.dumps([loc, frames, an], ensure_ascii=False)
    assert not any(w in text for w in ('"You"', "Fish 9", "Two Pair")), text[:300]
    assert an["streets"][0]["street"] == "preflop" and an["takeaway"] and an["end"]
    n_full = len(rec["board"] + rec["runout"])
    assert len(an["streets"]) == {0: 1, 3: 2, 4: 3, 5: 4}[n_full], (n_full, len(an["streets"]))
    end = frames[-1]["state"]
    assert end["over"] and len(end["board"]) == len(rec["board"])
    assert [s["stack"] for s in end["seats"]] == [s["start_stack"] - s["invested"] + s["won"] for s in rec["seats"]]
    assert end["pot"] == sum(s["invested"] for s in rec["seats"])
    for f in frames[:-1]:
        st = f["state"]
        assert st["pot"] == sum(s["invested"] for s in st["seats"]) and all(s["stack"] >= 0 for s in st["seats"])
    hid = app.db.list_hands(1)[0]["id"]
code, h = dispatch(app, "GET", f"/api/hand/{hid}")
assert code == 200 and h["analysis"]["streets"] and h["replay"] and h["raw"]["seats"][0]["name"] == "Du"
st = app.stats()
assert st["coach"]["vs_you"]
for w in ("too loose", "too tight", "bad call", "you call", "preflop:", "hands:"):
    assert w not in json.dumps([st["coach"], st["leaks"], st["top_mistakes"]], ensure_ascii=False).lower(), w
print("ok review, replay, German texts")

# a shortfall is never rated "good", and numbers read German
o = postflop([card("7h"), card("4h")], {**d_shove, "to_call": 1000, "pot": 2000}, "call", actions_shove, 100)
if int(dict(o["facts"])["Gewinnchance (geschätzt)"][:-2]) < int(dict(o["facts"])["Nötig zum Mitgehen"][:-2]):
    assert o["verdict"] != "ok", o
assert num(2.5) == "2,5" and num(3.0) == "3" and num(100.0, 0) == "100" and hand_words("T4o") == "10 und 4, verschiedene Farben"

# a reload keeps the running hand; undoing a finished hand takes it out and keeps its number
with tempfile.TemporaryDirectory() as tmp:
    path = tmp + "/h.sqlite"
    a1 = App(path)
    dispatch(a1, "POST", "/api/act", {"action": "call"})
    s1, a2 = a1.state(), App(path)
    s2 = a2.state()
    assert [s1[k] for k in ("seats", "board", "pot", "hand_no", "coach", "over")] == [s2[k] for k in ("seats", "board", "pot", "hand_no", "coach", "over")]
    while not a2.game.over:
        dispatch(a2, "POST", "/api/act", {"action": "call"})
    nr, count = a2.state()["hand_no"], a2.db.count()
    st = dispatch(a2, "POST", "/api/undo", {})[1]
    assert not st["over"] and st["hand_no"] == nr and a2.db.count() == count - 1 and st["review"] is None
    while not a2.game.over:
        dispatch(a2, "POST", "/api/act", {"action": "fold"})
    assert a2.state()["hand_no"] == nr == a2.db.list_hands(1)[0]["id"] and a2.db.count() == count
print("ok reload and undo")

# review round 2: huge bluffs are judged by size, one chance per situation, the takeaway picks the dearest mistake
from .cards import card, eval7, decider, describe_full, on_board, percent
_c = lambda s: [card(x) for x in s.split()]
_d = {"n_action": 0, "street": "turn", "board": _c("Ad Ks 9h Qc"), "pot": 1600, "to_call": 0, "current_bet": 0, "stack": 9600,
      "street_invested": 0, "villains": [{"seat": 1, "stack": 10000}], "to": 9600, "legal": {"raise": True}}
_o = postflop(_c("7h 2c"), _d, "raise", [], 100)
assert _o["verdict"] == "major" and _o["act"] == "All-in" and "96 bb" in _o["why"], _o
assert postflop(_c("7h 2c"), {**_d, "to": 800}, "raise", [], 100)["act"] == "Setzen"
assert percent(0.001) == "unter 1 %" and describe_full(eval7(_c("6h 6c 6d As 2h"))) == "Drilling Sechsen"
assert decider(eval7(_c("6h 6c 6d As 2h")), eval7(_c("6h 6c 6d Js 2h"))) == "Beikarte Ass schlägt Bube"
assert on_board(_c("Ah Jc"), _c("6d 3s 3h")) and not on_board(_c("Ah 3c"), _c("6d 3s 3h"))
import random as _random
from . import walk
from .analysis import review_hand
from .server import App
for _seed in range(60):
    _a = App(":memory:")
    _a.rng.seed(_seed)
    _a.new_table(_a.cfg)
    while not _a.game.over:
        _legal = _a.game.legal_actions(_a.game.seats[0])
        _a.act("call" if _legal["call"] else "check", 0)
    _rec, _rv = _a.game.record, review_hand(_a.game.record)
    for _s in walk.analyze(_rec, _rv)["streets"]:
        _mine = [d["simple"]["chance"] for d in _rv["decisions"] if d["street"] == _s["street"]]
        if _mine:
            assert [v for _, v in _s["chances"]] == [v for v in _mine if v], (_seed, _s, _mine)
print("ok review round 2")
