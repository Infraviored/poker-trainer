"""One finished hand for the review screens: German names, street-by-street analysis, replay frames."""
import random

from . import coach
from .bots import HAND_RANK, STYLES
from .cards import card_str, category, describe, equity, eval7, hand_class, hand_words, num

STREETS = ["preflop", "flop", "turn", "river"]
STREET_DE = {"preflop": "Vor dem Flop", "flop": "Flop", "turn": "Turn", "river": "River"}
N_BOARD = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}


def _name(seat):
    """Recomputed from the style, so hands stored with English names read German too."""
    if seat["is_hero"]:
        return "Du"
    if seat.get("bot") in STYLES:
        return f"{STYLES[seat['bot']]['label']} {seat['idx']}"
    return seat["name"]


def localize(rec):
    seats = [{**s, "name": _name(s),
              "hand_name": describe(s["hand_value"]) if s.get("hand_value") is not None else None}
             for s in rec["seats"]]
    return {**rec, "seats": seats, "actions": [{**a, "name": seats[a["seat"]]["name"]} for a in rec["actions"]]}


def _bb(chips, bb):
    return f"{num(chips / bb)} bb"


def act_text(a, seat, bb):
    me = seat["is_hero"]
    who = "Du" if me else f"{_name(seat)} ({seat['position']})"
    kind = a["type"]
    if kind in ("sb", "bb"):
        blind = "Small Blind" if kind == "sb" else "Big Blind"
        return f"{who} setzt den {blind} ({_bb(a['amount'], bb)})"
    if kind == "fold":
        return f"{who} passt"
    if kind == "check":
        return f"{who} {'checkst' if me else 'checkt'}"
    if kind == "call":
        return f"{who} {'gehst' if me else 'geht'} mit ({_bb(a['amount'], bb)})"
    if kind == "bet":
        return f"{who} setzt {_bb(a['to'], bb)}"
    return f"{who} {'erhöhst' if me else 'erhöht'} auf {_bb(a['to'], bb)}"


def _made(hero, board):
    made = category(eval7(hero + board))
    base = category(eval7(board)) if len(board) == 5 else coach._board_cat(board)
    if made == 0:
        text = "noch nichts, nur deine höchste Karte zählt"
    elif made > base:
        text = coach.CAT_DE[made]
    else:
        text = f"{coach.CAT_DE[made]}, das aber auf dem Tisch liegt (haben alle)"
    if len(board) < 5:  # cards that would turn it into a straight or better draw hand
        outs = 0
        for c in set(range(52)) - set(hero) - set(board):
            after = category(eval7(hero + board + [c]))
            if after in (4, 5, 8) and after > made and after > coach._board_cat(board + [c]):
                outs += 1
        if outs:
            text += f". {outs} Karten im Stapel würden dir eine Straße oder einen Flush geben"
    return text


def _takeaway(rec, review, hero, folded):
    worst = next((d for v in ("major", "minor") for d in review["decisions"] if d["verdict"] == v), None)
    out = []
    if worst:
        best = worst["simple"].get("best")
        out.append(f"Merk dir aus dieser Runde ({STREET_DE[worst['street']]}): {worst['simple']['why']}"
                   + (f" Besser: {best}." if best else ""))
        if hero["net"] > 0:
            out.append("Gewonnen hast du trotzdem, verlass dich aber nicht darauf.")
    else:
        out.append("Deine Züge waren in Ordnung.")
        if hero["net"] < 0:
            out.append("Dass Chips weg sind, lag an den Karten, nicht an dir.")
    board = rec["board"] + (rec.get("runout") or [])
    if folded and len(board) == 5:
        others = [eval7(s["cards"] + board) for s in rec["seats"] if not s["folded"]]
        if others and eval7(hero["cards"] + board) > max(others):
            out.append("Hinterher gesehen hätte deine Hand gewonnen. Das konntest du beim Weglegen nicht wissen.")
    return " ".join(out)


def analyze(rec, review):
    """Street by street. The estimate never reads opponents' cards; 'real' is hindsight."""
    seats, bb = rec["seats"], rec["bb"]
    hero = next(s for s in seats if s["is_hero"])
    mine = list(hero["cards"])
    actions = rec["actions"]
    full = list(rec["board"]) + list(rec.get("runout") or [])
    fold_street = next((STREETS.index(a["street"]) for a in actions if a["seat"] == hero["idx"] and a["type"] == "fold"), None)
    streets = []
    for i, street in enumerate(STREETS):
        n = N_BOARD[street]
        if len(full) < n:
            break
        board = full[:n]
        dealt = len(rec["board"]) >= n
        after = fold_street is not None and i > fold_street
        decision = next((d for d in reversed(rec["hero_decisions"]) if d["street"] == street and d["chosen"]), None)
        if decision:
            seen = actions[:decision["n_action"]]
            villains = [v["seat"] for v in decision["villains"]]
        else:
            seen = [a for a in actions if STREETS.index(a["street"]) <= i]
            gone = {a["seat"] for a in seen if a["type"] == "fold"}
            villains = [s["idx"] for s in seats if s["idx"] != hero["idx"] and s["idx"] not in gone]
        est = real = None
        if villains:
            rng = random.Random(97 * i + sum(mine) * 53 + sum(board))
            est = round(coach.estimate_equity(mine, board, [coach._range_of(v, seen) for v in villains], rng, n=500) * 100)
            real = round(equity(mine, [seats[v]["cards"] for v in villains], board, n=600, rng=rng) * 100)
        if n:
            made = _made(mine, board)
        else:
            cls = hand_class(*mine)
            made = f"{hand_words(cls)} (Platz {HAND_RANK.get(cls, 168) + 1} von 169 Starthänden)"
        streets.append({
            "street": street, "label": STREET_DE[street], "board": [card_str(c) for c in board],
            "dealt": dealt, "after_exit": after,
            "actions": [act_text(a, seats[a["seat"]], bb) for a in actions if a["street"] == street],
            "made": made, "opponents": len(villains), "chance": est, "chance_real": real,
        })

    end = []
    winners = [seats[i] for i in rec["winners"]]
    names = " und ".join(_name(s) for s in winners)
    verb = "gewinnen" if len(winners) > 1 else "gewinnst" if winners[0]["is_hero"] else "gewinnt"
    if rec["showdown"]:
        shown = describe(winners[0]["hand_value"]) if winners[0].get("hand_value") is not None else ""
        end.append(f"Aufgedeckt: {names} {verb}" + (f" mit: {shown}." if shown else "."))
    else:
        end.append(f"Alle anderen haben gepasst, {names} {verb} ohne Aufdecken.")
    net = round(hero["net"] / bb, 1)
    end.append("Dein Stapel bleibt gleich." if net == 0 else f"Für dich: {'+' if net > 0 else ''}{num(net)} bb.")
    if fold_street is not None:
        end.append(f"Du hast {'vor dem Flop' if fold_street == 0 else 'auf dem ' + STREET_DE[STREETS[fold_street]]} gepasst.")
        if len(full) == 5:
            end.append(f"Mit allen Tischkarten hättest du gehabt: {coach.CAT_DE[category(eval7(mine + full))]}.")
    return {"streets": streets, "end": " ".join(end), "takeaway": _takeaway(rec, review, hero, fold_street is not None)}


def replay(rec):
    """Table states for stepping through the hand, shaped like Game.state(), all cards open."""
    bb = rec["bb"]
    seats = [{"idx": s["idx"], "name": _name(s), "is_hero": s["is_hero"], "position": s["position"],
              "stack": s["start_stack"], "invested": 0, "street_invested": 0, "folded": False, "allin": False,
              "won": 0, "cards": [card_str(c) for c in s["cards"]], "hand_name": None,
              "style": s.get("bot") or "hero"} for s in rec["seats"]]
    board = [card_str(c) for c in rec["board"]]
    frames = []
    street = 0

    def frame(caption, actor=None, **extra):
        state = {"board": board[:N_BOARD[STREETS[street]]], "runout": [], "bb": bb, "button": rec["button"],
                 "pot": sum(s["invested"] for s in seats), "to_act": actor, "over": False, "showdown": False,
                 "winners": [], "seats": [dict(s) for s in seats]}
        state.update(extra)
        frames.append({"caption": caption, "state": state})

    def put(a):
        s = seats[a["seat"]]
        if a["type"] == "fold":
            s["folded"] = True
        s["stack"] -= a["amount"]
        s["invested"] += a["amount"]
        s["street_invested"] += a["amount"]
        s["allin"] = s["stack"] <= 0

    def deal(upto):
        nonlocal street
        while street < upto and len(board) >= N_BOARD[STREETS[street + 1]]:
            street += 1
            for s in seats:
                s["street_invested"] = 0
            shown = " ".join(c.replace("T", "10").translate(str.maketrans("cdhs", "♣♦♥♠"))
                             for c in board[:N_BOARD[STREETS[street]]])
            frame(f"{STREET_DE[STREETS[street]]}: {shown}")

    for a in rec["actions"]:
        if a["forced"]:
            put(a)
    frame("Karten verteilt, Blinds gesetzt")
    for a in rec["actions"]:
        if a["forced"]:
            continue
        deal(STREETS.index(a["street"]))
        put(a)
        frame(f"{STREET_DE[a['street']]}: {act_text(a, rec['seats'][a['seat']], bb)}", a["seat"])
    deal(3)
    for s, r in zip(seats, rec["seats"]):
        s.update(invested=r["invested"], won=r["won"], stack=r["start_stack"] - r["invested"] + r["won"], street_invested=0,
                 hand_name=describe(r["hand_value"]) if r.get("hand_value") is not None else None)
    names = " und ".join(_name(rec["seats"][i]) for i in rec["winners"])
    verb = "gewinnen" if len(rec["winners"]) > 1 else "gewinnst" if rec["seats"][rec["winners"][0]]["is_hero"] else "gewinnt"
    frame(f"Ende: {names} {verb}", over=True, winners=rec["winners"], showdown=rec["showdown"],
          runout=[card_str(c) for c in rec.get("runout") or []], pot=sum(s["invested"] for s in rec["seats"]))
    return frames
