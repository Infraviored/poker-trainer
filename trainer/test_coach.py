"""python3 -m trainer.test_coach : plays many hands through the API and checks the live verdict."""
import json
import random
import tempfile

from .walk import shown_pot
from . import basics
from .ranges import recommend
from .coach import _effective_pot, _range_of, _why_move, estimate_equity, postflop, preflop
from .cards import card, hand_words, num
from .server import App, dispatch
from .walk import analyze, localize, replay

rng = random.Random(1)
aa = estimate_equity([card("As"), card("Ah")], [], [(1.0, [], None)], rng, n=2000)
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

# short-stack preflop open-shove should not be flagged as unusual sizing
out_jam = preflop("AA", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 1200,
                         "street_invested": 0, "to": 1200}, "raise", "raise", "rfi", 0, 100)
assert out_jam["verdict"] == "ok", out_jam

early = preflop("66", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 10000, "street_invested": 0,
                       "villains": [{}] * 7}, "fold", "raise", "rfi", 0, 100, hero_pos="UTG")
assert early["verdict"] == "close" and early["best"] is None and "Paar auf der Hand" in early["tags"], early
assert preflop("AA", {"n_action": 0, "pot": 150, "to_call": 100, "stack": 10000, "street_invested": 0},
               "fold", "raise", "rfi", 0, 100)["verdict"] == "major"

raised = [{"street": "preflop", "seat": 1, "type": "raise", "amount": 250, "forced": False}]
bb_call = {"street": "preflop", "n_action": 1, "pot": 400, "to_call": 150, "stack": 9900, "street_invested": 100, "villains": [{"seat": 1}]}
a5 = preflop("A5o", bb_call, "call", "fold", "vs_open", 0, 100, actions=raised)
assert a5["verdict"] == "close" and "27 %" in a5["why"] and a5["best"] is None, a5
assert preflop("72o", bb_call, "call", "fold", "vs_open", 0, 100, actions=raised)["verdict"] == "major"

# the edge of the chart: either answer is fine, and it is no mistake; clear cases stay clear
def _pre(hand, pos, chosen, to=None, sit="rfi"):
    rec = recommend(hand, pos, sit)[0]
    d = {"n_action": 0, "pot": 150, "to_call": 100, "current_bet": 100, "stack": 10000, "street_invested": 0, "to": to}
    return preflop(hand, d, chosen, rec, sit, 0, 100, hero_pos=pos)


for hand, pos, chosen, to in (("98s", "UTG", "fold", None), ("A9s", "MP", "fold", None), ("A4s", "UTG", "raise", 250),
                              ("76s", "UTG", "raise", 250), ("K2s", "BTN", "fold", None)):
    c = _pre(hand, pos, chosen, to)
    assert c["verdict"] == "close" and c["best"] is None and "Beides ist in Ordnung" in c["why"] and not c["explain"], (hand, pos, c)
for hand, pos, chosen, to in (("AA", "UTG", "fold", None), ("72o", "UTG", "raise", 250), ("72o", "BTN", "raise", 250),
                              ("ATs", "MP", "fold", None), ("A9s", "BTN", "fold", None), ("A4s", "UTG", "raise", 10000),
                              ("A4s", "UTG", "call", None)):
    c = _pre(hand, pos, chosen, to)
    assert c["verdict"] in ("minor", "major"), (hand, pos, chosen, c)

# small blind behind a limper with an edge hand: all three are fine, and no memory rule speaks against it
def _sb(hand, chosen, pos="SB", sit="limped", to=None):
    d = {"n_action": 0, "pot": 250, "to_call": 50, "current_bet": 100, "stack": 9950, "street_invested": 50, "to": to}
    return preflop(hand, d, chosen, recommend(hand, pos, sit, None, 1)[0], sit, 1, 100, hero_pos=pos, n_players=8)


for hand in ("A8o", "A7o"):
    for chosen, to in (("fold", None), ("call", None), ("raise", 400)):
        c = _sb(hand, chosen, to=to)
        assert c["verdict"] == "close" and c["best"] is None and "halben Preis" in c["why"], (hand, chosen, c)
    rule = basics.preflop(hand, "SB", 8, "limped", None, 1, recommend(hand, "SB", "limped", None, 1)[0])
    assert rule["hit"] is None and "mitgehen" in rule["note"], rule
assert _sb("A8o", "raise", to=10000)["verdict"] != "close"  # a shove is not a matter of taste
assert _sb("AKo", "call")["verdict"] == "major" and _sb("72o", "call")["verdict"] == "major"  # core and junk
assert _sb("A8o", "call", pos="CO")["verdict"] == "major"  # other seats as before
assert _sb("A4o", "call", sit="rfi")["verdict"] != "close"  # nobody limped: as before

# a bot that bets every street late is strong; a thin call there is not green
_board = [card(c) for c in ("Kd", "8s", "4c", "2h", "9d")]
_line_ = [{"street": s, "seat": 1, "type": "bet", "amount": a, "pot_after": p + a, "forced": False}
          for s, a, p in (("flop", 300, 500), ("turn", 700, 1100), ("river", 1900, 2500))]
_loose = estimate_equity([card("8h"), card("7h")], _board, [(1.0, [], "tag")], random.Random(1), n=2000)
_tight = estimate_equity([card("8h"), card("7h")], _board, [_range_of(1, _line_, "tag")], random.Random(1), n=2000)
assert _tight < _loose - 0.3, (_loose, _tight)

app = App(":memory:")
seen = set()
for _ in range(400):
    g = app.game
    while not g.over:
        legal = g.legal_actions(g.seats[0])
        kind = rng.choice(["fold", "call", "call", "raise"])
        st = app.act(kind, legal["max_raise_to"] if rng.random() < 0.05 else legal["min_raise_to"])
        c = st["coach"]
        assert c and c["why"] and c["facts"] and len(c["explain"]) <= 2 and c["verdict"] in ("ok", "note", "close", "minor", "major"), c
        assert "cards" not in json.dumps(c)
        seen.add((c["street"], c["verdict"]))
    assert all(d["simple"] for d in app.last_review["decisions"])
    for s in app.game.seats[1:]:
        if s.stack == 0:
            app.seat_player(s.idx)
    assert app.next_hand()["coach"] is None or app.game.over
app.stats()
print("ok", len(seen), "street/verdict combinations")

# every reason has to be true for the rank of the hand: a 3-bet with 98s is not "one of the strongest"
for hand, strongest in (("98s", False), ("A5s", False), ("AA", True), ("AKo", True)):
    why = " ".join(preflop(hand, bb_call, "raise", "raise", "vs_open", 0, 100, actions=raised)["explain"][:1])
    assert ("gehört zu den stärksten" in why) == strongest, (hand, why)
    assert strongest or "keine der stärksten" in why.lower(), why
assert "stark genug, um mehr" not in _why_move("call", "vs_open", 150, "TT")
assert "triffst du zu selten" not in _why_move("fold", "vs_4bet+", 150, "TT")
assert "haben deshalb meist Schwächeres" not in _why_move("raise", "limped", 100, "76s")
# a fold against a raise names who raised from where and only hands that really are ahead
open_utg1 = [{"street": "preflop", "type": "raise", "seat": 4, "name": "Solide 5", "forced": False}]
why = _why_move("fold", "vs_open", 300, "KJo", open_utg1)
assert why.startswith("Gegen seine Erhöhung liegst du oft hinten") and "so viel" not in why, why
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
    assert end["pot"] == shown_pot([s["invested"] for s in rec["seats"]])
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

# no price of calling where the point is to raise; it stays where calling or folding is the question
def _price(o):
    return any(k in ("Mitgehen kostet", "Nötige Gewinnchance") for k, _ in o["facts"]) or "Du zahlst" in " ".join(o["explain"])


assert not _price(preflop("AA", bb_call, "raise", "raise", "vs_open", 0, 100, actions=raised))
assert _price(preflop("AA", bb_call, "fold", "raise", "vs_open", 0, 100, actions=raised))
assert _price(preflop("72o", bb_call, "call", "fold", "vs_open", 0, 100, actions=raised))
assert _price(preflop("A5s", bb_call, "call", "call", "vs_open", 0, 100, actions=raised))

# the result line says why
from .walk import result_reason


def _rec(showdown, winners, hands, folded=(), bb_=100):
    seats = [{"idx": i, "is_hero": i == 0, "name": "Du" if i == 0 else f"Gegner {i}", "folded": i in folded,
              "hand_value": eval7(_c(h)) if showdown and i not in folded else None} for i, h in enumerate(hands)]
    return {"seats": seats, "winners": winners, "showdown": showdown,
            "actions": [{"seat": i, "type": "fold", "street": "preflop"} for i in folded]}


assert "Alle anderen haben gepasst" in result_reason(_rec(False, [0], ["As Ah", "Ks Kh"], folded=(1,)))
_t = result_reason(_rec(True, [0], ["As Ah 2c 7d 9s", "Ks Kh 2c 7d 9s"]))
assert "Paar Asse" in _t and "Ass schlägt König" in _t, _t
_t = result_reason(_rec(True, [1], ["Qs Qh 2c 7d 9s", "Ks Kh 2c 7d 9s"]))
assert _t.startswith("Gegner 1") and "König schlägt Dame" in _t, _t
_t = result_reason(_rec(True, [1], ["As 2h 2c 7d 9s", "Ks Kh 2c 7d 9s"], folded=(0,)))
assert _t.startswith("Du hast vor dem Flop gepasst"), _t
print("ok price and result reason")

# the short line at the table, the highlighted cards and the pot without the unmatched part
from .cards import best_five, card_str
from .walk import result_line, real_winners, shown_pot, winning_cards

_b = "9h 5c 8c 6h 3d"
_r = _rec(True, [1], ["As Kd " + _b, "Qh 7c " + _b])
for _s, _hole in zip(_r["seats"], (["As", "Kd"], ["Qh", "7c"])):
    _s["cards"] = _c(" ".join(_hole))
_r["board"] = _c(_b)
assert result_line(_r) == "Gegner 1 gewinnt: Straße 5 bis 9", result_line(_r)
assert winning_cards(_r) == sorted(["9h", "5c", "8c", "6h", "7c"]), winning_cards(_r)
assert result_line(_rec(False, [0], ["As Ah", "Ks Kh"], folded=(1,))) == "Du gewinnst: alle anderen haben gepasst"
assert describe_full(eval7(_c("Ah 2c 3d 4s 5h"))) == "Straße Ass bis 5"
assert shown_pot([1950, 700, 100]) == 700 + 700 + 100  # the 12,5 bb nobody called go back
_side = _rec(True, [0, 1], ["2s 3h 9h 5c 8c 6h Kd", "As Ah 9h 5c 8c 6h Kd"])
_side["seats"][0].update(invested=5000, won=4000)
_side["seats"][1].update(invested=1000, won=2000)
assert real_winners(_side) == [1], real_winners(_side)
print("ok result line, highlight, pot")

# the explanation is short: at most two sentences, nothing twice, and the suit is named when it decides
_first = {"n_action": 0, "street": "preflop", "pot": 150, "to_call": 100, "stack": 10000, "street_invested": 0, "villains": [{}] * 6}
_s = preflop("A9s", _first, "raise", "raise", "rfi", 0, 100, hero_pos="MP")
assert _s["explain"][0] == "Nur weil beide gleichfarbig sind: ungleichfarbig wäre Passen richtig.", _s["explain"]
_o = preflop("A9o", _first, "fold", "fold", "rfi", 0, 100, hero_pos="MP")
assert _o["explain"][0] == "Nur weil die Farben verschieden sind: gleichfarbig wäre Erhöhen richtig.", _o["explain"]
assert "Nur weil" not in " ".join(preflop("AKs", _first, "raise", "raise", "rfi", 0, 100, hero_pos="MP")["explain"])
for _r in (_s, _o):
    _all = " ".join(_r["explain"])
    assert "Faustregel" not in _all and "169" not in _all and len(_r["explain"]) <= 2, _all
    assert dict(_r["facts"])["Lage"] == "MP: noch niemand dabei", _r["facts"]
print("ok short explanation")

# the text for an AI coach: old verdicts are graded again, in portions, and it stays short enough to paste
from .analysis import RULES, regrade

_app = App(":memory:")
for _i in range(120):
    while not _app.game.over:
        _app.act(rng.choice(["fold", "call", "call", "raise"]), _app.game.legal_actions(_app.game.seats[0])["min_raise_to"])
    _app.next_hand()
_n = _app.db.count()
assert _app.db.stale_ids(RULES) == []
for _hid, _rec, _rv in _app.db.all_raw():
    _app.db.update_review(_hid, {**_rv, "rules": "old", "n_mistakes": 99})
assert len(_app.db.stale_ids(RULES)) == _n
code, _out = dispatch(_app, "POST", "/api/coachreport")
assert code == 200 and ("done" in _out or "text" in _out)
_steps = 0
while "text" not in (_out := _app.coach_report(budget=0.2)):
    assert _out["done"] <= _out["total"] == _n
    _steps += 1
assert _app.db.stale_ids(RULES) == [] and all(rv["n_mistakes"] < 99 for _, _, rv in _app.db.all_raw())
_t = _out["text"]
assert len(_t) <= 25000 and f"{_n} Hände" in _t and "genau 3 konkrete Regeln" in _t, len(_t)
assert all(h in _t for h in ("## Gesamt", "## Wo das Geld bleibt", "## Gegnertypen", "größten Verlusthände")), _t[:500]
_hid, _rec, _rv = _app.db.all_raw()[0]
assert regrade(_rec, dict(_rv)) == _rv  # grading again changes nothing
print("ok coach report,", len(_t), "characters")
