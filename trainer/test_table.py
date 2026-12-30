"""Stacks that carry over: busted and newly seated players, short tables, side pots, reload.

    python3 -m trainer.test_table
"""
import json
import os
import pickle
import random
import tempfile

from . import ranges, report
from .cards import card_str
from .game import Game, Seat
from .server import App, dispatch


class Shove:
    """Stands in for a bot: puts everything in."""
    style = "tag"

    def decide(self, game, seat):
        legal = game.legal_actions(seat)
        if legal["raise"]:
            return "raise", legal["max_raise_to"]
        return ("call" if legal["call"] else "check"), 0


def card(s):
    return next(c for c in range(52) if card_str(c) == s)


def table(stacks, seed=1):
    seats = [Seat(0, "Du", stacks[0], is_hero=True)] + [Seat(i, f"S{i}", s, bot=Shove()) for i, s in enumerate(stacks[1:], 1)]
    return Game(seats, bb=100, rng=random.Random(seed))


# an empty seat is not dealt in; button and blinds go round without it
g = table([10000, 0, 10000, 10000])
for _ in range(9):
    g.new_hand()
    assert g.seats[1].cards == [] and g.seats[1].position == "" and g.seats[1].folded
    assert sorted(s.position for s in g.seats if s.position) == ["BB", "BTN", "SB"] and g.button != 1
    assert g.record["n_players"] == 3 and {a["seat"] for a in g.actions if a["forced"]} <= {0, 2, 3}
    while not g.over:
        g.act(0, "fold")
    for s in (g.seats[0], g.seats[2], g.seats[3]):
        s.stack = 10000

# one opponent left: heads-up, the button posts the small blind
g = table([10000, 0, 0, 10000])
g.new_hand()
assert sorted(s.position for s in g.seats if s.position) == ["BB", "BTN"]
assert next(a for a in g.actions if a["type"] == "sb")["seat"] == g.button

# nobody left: says so and changes nothing
g = table([10000, 0, 0])
try:
    g.new_hand()
    raise AssertionError("dealt without an opponent")
except ValueError:
    assert g.hand_no == 0

# blinds that put everyone all-in run out by themselves
for seed in range(6):
    g = table([40, 30], seed)
    g.new_hand()
    while not g.over:
        g.act(0, "call")
    assert len(g.board) == 5 and sum(s.stack for s in g.seats) == 70

# side pots with three stack sizes: the best hand is short, the second best in the middle
for seed in range(6):
    g = table([10000, 3000, 6000], seed)
    g.new_hand()
    assert not g.over
    hands = {1: ("As", "Ah"), 2: ("Ks", "Kh"), 0: ("Qs", "Qh")}
    # the bots already acted on random cards; the showdown is what is tested
    for i, cs in hands.items():
        g.seats[i].cards = [card(c) for c in cs]
    used = [c for s in g.seats for c in s.cards] + g.board
    deal = [card(c) for c in ("2c", "7d", "9s", "3c", "4d")]
    rest = [c for c in range(52) if c not in used and c not in deal]
    g.deck = list(reversed([rest[0], *deal[:3], rest[1], deal[3], rest[2], deal[4]]))
    while not g.over:
        g.act(0, "call")
    won = {s.idx: s.won for s in g.seats}
    assert sum(s.stack for s in g.seats) == 19000, won
    hero_in = g.seats[0].invested
    assert won[1] == 9000 and won[2] == 6000 and won[0] == hero_in - 6000, won

# the chart for the first to act at a short table is the one with as many players behind him
assert [ranges.chart_position("UTG", n) for n in (4, 5, 6, 7, 8)] == ["UTG", "HJ", "MP", "UTG+1", "UTG"]


# ------------------------------------------------------------ the app
def play(app):
    while not app.game.over:
        legal = app.game.legal_actions(app.game.seats[0])
        kind = rng.choice(["fold", "call", "call", "raise"])
        app.act(kind, legal["max_raise_to"] if rng.random() < 0.1 else legal["min_raise_to"] or 0)


rng = random.Random(3)
folder = tempfile.mkdtemp()
path = os.path.join(folder, "t.sqlite")
app = App(path)
app.rng.seed(3)
assert app.cfg["mode"] == "cash"
# play with nobody re-seated, one more seat emptying every few hands, until the hero is alone
sizes = set()
for k in range(600):
    play(app)
    sizes.add(app.game.record["n_players"])
    st = app.state()
    assert all(s["free"] == (s["stack"] == 0 and not s["is_hero"]) for s in st["seats"])
    assert abs(sum(1 for s in app.game.record["seats"] if not s["out"]) - app.game.record["n_players"]) == 0
    live = [s for s in app.game.seats[1:] if s.stack > 0]
    if k % 8 == 7 and live:  # not every table busts on its own
        live[-1].stack = 0
        st = app.state()
    if st["need_player"]:
        break
    dispatch(app, "POST", "/api/next", {})
st = app.state()
assert st["need_player"] and {2, 3} <= sizes, sizes
assert dispatch(app, "POST", "/api/next", {})[0] == 400 and app.game.over

# free seats and stacks survive a reload (the server saves after every request; so does this test)
app.save_session()
stacks = [s.stack for s in app.game.seats]
again = App(path)
assert [s.stack for s in again.game.seats] == stacks and again.state()["need_player"]

# a new player: configured type, buy-in, dealt in from the next hand
free = next(s.idx for s in app.game.seats[1:] if s.stack == 0)
assert dispatch(app, "POST", "/api/seat", {"idx": 0})[0] == 400
code, st = dispatch(app, "POST", "/api/seat", {"idx": free})
assert code == 200 and st["seats"][free]["stack"] == 10000 and not st["seats"][free]["free"] and st["seats"][free]["cards"] == []
assert app.game.seats[free].bot.style == app.cfg["bots"][free - 1]["style"] and not st["need_player"]
assert dispatch(app, "POST", "/api/seat", {"idx": free})[0] == 400
dispatch(app, "POST", "/api/next", {})
assert app.game.record["n_players"] == 2 and app.game.seats[free].cards
# "Nochmal" at a short table
while app.game.over:
    dispatch(app, "POST", "/api/next", {})
before = app.state()
app.act("call", 0)
after = app.undo()
assert [s["cards"] for s in after["seats"]] == [s["cards"] for s in before["seats"]] and after["pot"] == before["pot"]
assert dispatch(app, "POST", "/api/seat", {"idx": free})[0] == 400  # mid-hand

# review, replay, history, report and statistics read hands with empty seats
for h in app.db.list_hands(600):
    code, got = dispatch(app, "GET", f"/api/hand/{h['id']}")
    assert code == 200, got
    dealt = [s for s in got["raw"]["seats"] if not s["out"]]
    assert len(dealt) == got["raw"]["n_players"] and all(f["state"]["seats"] for f in got["replay"])
    json.dumps(got)
assert report.build(app.db.all_raw())
assert app.stats()

# stored settings from the time practice was the default are switched once, and only once
app.cfg = {k: v for k, v in app.cfg.items() if k != "carry_over"}
app.cfg["mode"] = "practice"
app.save_session()
app = App(path)
assert app.cfg["mode"] == "cash"
dispatch(app, "POST", "/api/new_table", {**app.cfg, "mode": "practice"})
assert App(path).cfg["mode"] == "practice"
for f in os.listdir(folder):
    os.remove(os.path.join(folder, f))
os.rmdir(folder)
print("ok stacks carry over, short tables, side pots, reload")
