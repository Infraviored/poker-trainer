"""What an opponent's bets, raises, calls and checks after the flop say about his two cards.

Every two-card combo gets a kind of hand on that street's board (air, draw, pair, ...). The
table range_weights.json holds, per type of player, street and action (with its size), how often
the trainer's bots do exactly that with that kind of hand; it is measured by calibrate.py. A guessed
combo is then weighted by all the opponent did in this hand. The type is what the seat's name shows
the hero anyway; no real opponent cards are involved.
"""
import json
import os

from .cards import category, eval7

N_KINDS = 7  # 0 nothing, 1 draw, 2 weak pair, 3 top pair, 4 top pair good kicker / overpair, 5 two pair or trips, 6 straight or better
STREET_INDEX = {"flop": 1, "turn": 2, "river": 3}
TABLE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "range_weights.json")
try:
    with open(TABLE_FILE) as _f:
        TABLE = json.load(_f)
except FileNotFoundError:  # only while calibrate.py writes the first one
    TABLE = {}


def _draw(cards, board):
    full = list(cards) + list(board)
    for s in range(4):
        if sum(c & 3 == s for c in full) == 4 and any(c & 3 == s for c in cards):
            return True
    ranks = {c >> 2 for c in full}
    mine = {c >> 2 for c in cards}
    if 12 in ranks:
        ranks.add(-1)
    if 12 in mine:
        mine.add(-1)
    return any(len(ranks & w) == 4 and mine & w for w in (set(range(lo, lo + 5)) for lo in range(-1, 9)))


def kind(a, b, board):
    value = eval7([a, b] + list(board))
    if category(value) >= 4 and (len(board) < 5 or value > eval7(board)):
        return 6
    x, y = a >> 2, b >> 2
    ranks = [c >> 2 for c in board]
    top = max(ranks)
    if x == y:
        return 5 if x in ranks else 4 if x > top else 2
    hit = [r for r in (x, y) if r in ranks]
    if len(hit) == 2 or (hit and ranks.count(hit[0]) >= 2):
        return 5
    if hit:
        if hit[0] != top:
            return 2
        return 4 if (y if hit[0] == x else x) >= 9 else 3
    return 1 if len(board) < 5 and _draw((a, b), board) else 0


def action_key(a, facing):
    """An action with its size relative to the pot before it."""
    put = a["amount"]
    frac = put / max(1, a["pot_after"] - put) if "pot_after" in a else 0.6
    t = a["type"]
    if t in ("check", "fold"):
        return "x" if t == "check" else "f"
    if t == "call":
        return "c1" if frac <= 0.25 else "c2" if frac <= 0.4 else "c3"
    if facing:
        return "r1" if frac <= 1.0 else "r2"
    return "b1" if frac <= 0.45 else "b2" if frac <= 0.9 else "b3" if frac <= 1.5 else "b4"


def history(seat, actions):
    """[(street index, key)] of everything this seat did after the flop."""
    out, bet_on = [], set()
    for a in actions:
        st = STREET_INDEX.get(a["street"])
        if st is None:
            continue
        if a["seat"] == seat and a["type"] != "fold":
            out.append((st, action_key(a, st in bet_on)))
        if a["type"] in ("bet", "raise"):
            bet_on.add(st)
    return out


_KINDS = {}  # board -> {combo: kind}


def weights(combos, board, hist, style=None):
    """One weight per combo: how well it fits what the seat did on each street."""
    out = [1.0] * len(combos)
    for st, key in hist:
        row = (TABLE.get(style) or TABLE.get("all", {})).get(f"{st}:{key}")
        if not row or len(board) < st + 2:
            continue
        seen = tuple(board[:st + 2])
        cache = _KINDS.get(seen)
        if cache is None:
            if len(_KINDS) > 64:
                _KINDS.clear()
            cache = _KINDS[seen] = {}
        for i, c in enumerate(combos):
            k = cache.get(c)
            if k is None:
                k = cache[c] = kind(c[0], c[1], seen)
            out[i] *= row[k]
    return out
