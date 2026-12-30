"""One finished hand for the review screens: German names, street-by-street analysis, replay frames."""
import random

from . import coach
from .bots import HAND_RANK, STYLES
from .cards import best_five, card_str, category, decider, describe, describe_full, equity, eval7, hand_class, hand_words, num, on_board, percent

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


FOLDED_AT = {"preflop": "vor dem Flop", "flop": "auf dem Flop", "turn": "auf dem Turn", "river": "auf dem River"}


def uncalled(invested, i):
    """Chips of seat i nobody matched: they come back and were never part of the pot."""
    return max(0, invested[i] - max(v for k, v in enumerate(invested) if k != i))


def shown_pot(invested):
    return sum(invested) - sum(uncalled(invested, i) for i in range(len(invested)))


def real_winners(rec):
    """Without a seat that only got its own unmatched bet back."""
    seats = rec["seats"]
    if not all("invested" in s and "won" in s for s in seats):
        return rec["winners"]
    put = [s["invested"] for s in seats]
    return [i for i in rec["winners"] if seats[i]["won"] > uncalled(put, i)] or rec["winners"]


def result_line(rec):
    """The one short line at the table: who won and with what."""
    seats = rec["seats"]
    winners = [seats[i] for i in real_winners(rec)]
    hero_won = any(w["is_hero"] for w in winners)
    who = "Du gewinnst" if hero_won and len(winners) == 1 else (
        f"{_name(winners[0])} gewinnt" if len(winners) == 1 else " und ".join(_name(w) for w in winners) + " gewinnen")
    if not rec["showdown"]:
        return f"{who}: alle anderen haben gepasst"
    best = max(w["hand_value"] for w in winners)
    if len(winners) > 1:
        if all(w["hand_value"] == best for w in winners):
            return f"Geteilt: {describe_full(best)}"
        return "Pot geteilt, weil jemand All-in war"
    others = [s["hand_value"] for s in seats if not s["folded"] and s["idx"] != winners[0]["idx"]]
    lose = max(others, default=best)
    text = f"{who}: {describe_full(best)}"
    why = decider(best, lose)
    if why:
        return f"{text}, {why.removeprefix('Beikarte ')}" if len(text) + len(why) < 46 else text
    longer = f"{text} schlägt {describe_full(lose)}"
    return longer if hero_won and len(longer) <= 48 else text


def winning_cards(rec):
    """The winners' five cards, for the highlight at the table; none when everyone else gave up."""
    if not rec["showdown"]:
        return []
    winners = [rec["seats"][i] for i in real_winners(rec)]
    best = max(w["hand_value"] for w in winners)
    return sorted({card_str(c) for w in winners if w["hand_value"] == best for c in best_five(w["cards"], rec["board"])})


def result_reason(rec):
    """One or two sentences: did the cards decide, or did everyone else give up, and which hand beat which."""
    seats = rec["seats"]
    hero = next(s for s in seats if s["is_hero"])
    winners = [seats[i] for i in real_winners(rec)]
    others = [w for w in winners if not w["is_hero"]]
    names = " und ".join(_name(w) for w in winners)
    verb = "gewinnen" if len(winners) > 1 else "gewinnt"
    folded = next((a["street"] for a in rec["actions"] if a["seat"] == hero["idx"] and a["type"] == "fold"), None)
    gave_up = f"Du hast {FOLDED_AT[folded]} gepasst. " if folded else ""
    if not rec["showdown"]:
        if hero in winners:
            return "Du gewinnst: Alle anderen haben gepasst. Deine Karten spielten keine Rolle."
        return f"{gave_up}{names} {verb}, weil alle anderen gepasst haben. Kein Aufdecken."
    best = max(w["hand_value"] for w in winners)
    shown = describe_full(best)
    if folded:
        return f"{gave_up}{names} {verb} beim Aufdecken mit {shown}."
    if hero in winners and others:
        if all(w["hand_value"] == hero["hand_value"] for w in others):
            return f"Geteilt: Du und {' und '.join(_name(w) for w in others)} habt gleich starke Hände ({shown})."
        return f"Der Pot wird geteilt, weil jemand All-in war. Du bekommst einen Teil mit {describe_full(hero['hand_value'])}."
    if hero in winners:
        rest = [s for s in seats if not s["folded"] and s is not hero]
        lose = max(s["hand_value"] for s in rest)
        mine = describe_full(hero["hand_value"])
        why = decider(hero["hand_value"], lose)
        if hero["hand_value"] < lose:  # a side pot only
            return f"Du gewinnst einen Teil des Pots beim Aufdecken mit {mine}."
        if why:
            return f"Du gewinnst beim Aufdecken: {mine}, {why}."
        return f"Du gewinnst beim Aufdecken: Dein Blatt ({mine}) schlägt {describe_full(lose)}."
    why = decider(best, hero["hand_value"])
    if why:
        return f"{names} {verb} beim Aufdecken: {shown}, {why}."
    return f"{names} {verb} beim Aufdecken: {shown} schlägt dein Blatt ({describe_full(hero['hand_value'])})."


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
    if made == 0:
        text = "noch nichts, nur deine höchste Karte zählt"
    elif not on_board(hero, board):
        text = coach.CAT_DE[made]
    else:
        text = f"{coach.CAT_DE[made]}, das aber auf dem Tisch liegt (haben alle)"
    if len(board) < 5:  # cards that would turn it into a straight or better draw hand
        outs, kinds = 0, set()
        for c in set(range(52)) - set(hero) - set(board):
            after = category(eval7(hero + board + [c]))
            if after in (4, 5, 8) and after > made and after > coach._board_cat(board + [c]):
                outs += 1
                kinds |= {"eine Straße", "einen Flush"} if after == 8 else {"eine Straße" if after == 4 else "einen Flush"}
        if outs:
            text += f". {outs} Karten im Stapel würden dir {' oder '.join(sorted(kinds, reverse=True))} geben"
    return text


def _takeaway(rec, review, hero, folded):
    bad = next((l for v in ("major", "minor") if (l := [d for d in review["decisions"] if d["verdict"] == v])), [])
    worst = max(bad, key=lambda d: d.get("cost_bb", 0), default=None)
    out = []
    if worst:
        best = worst["simple"].get("best")
        label = f"{STREET_DE[worst['street']]}, dein teuerster Fehler" if len(bad) > 1 else STREET_DE[worst["street"]]
        out.append(f"Merk dir aus dieser Runde ({label}): {worst['simple']['why']}"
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
            villains = [s["idx"] for s in seats if s["idx"] != hero["idx"] and s["idx"] not in gone and not s.get("out")]
        # one chance per situation: where hero acted it is the number of the verdict, never a second estimate
        mine_here = [d for d in review["decisions"] if d["street"] == street]
        chances, real = [], None
        for k, d in enumerate(mine_here):
            value = d["simple"].get("chance")
            if value:
                which = f", dein {k + 1}. Zug" if len(mine_here) > 1 else ""
                chances.append([f"Gewinnchance (geschätzt){which}", value])
        if villains:
            rng = random.Random(97 * i + sum(mine) * 53 + sum(board))
            if not mine_here and n:
                est = coach.estimate_equity(mine, board, [coach._range_of(v, seen, seats[v].get("bot")) for v in villains], rng, n=500)
                chances.append(["Gewinnchance (geschätzt, ohne Zug von dir)", percent(est)])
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
            "made": made, "opponents": len(villains), "chances": chances, "chance_real": real,
        })

    end = []
    end.append(result_reason(rec))
    net = round(hero["net"] / bb, 1)
    end.append("Dein Stapel bleibt gleich." if net == 0 else f"Für dich: {'+' if net > 0 else ''}{num(net)} bb.")
    if fold_street is not None:
        if len(full) == 5:
            end.append(f"Mit allen Tischkarten hättest du gehabt: {coach.CAT_DE[category(eval7(mine + full))]}.")
    return {"streets": streets, "end": " ".join(end), "takeaway": _takeaway(rec, review, hero, fold_street is not None)}


def replay(rec, review=None):
    """Table states for stepping through the hand, shaped like Game.state(), all cards open."""
    bb = rec["bb"]
    seats = [{"idx": s["idx"], "name": _name(s), "is_hero": s["is_hero"], "position": s["position"],
              "stack": s["start_stack"], "invested": 0, "street_invested": 0, "folded": bool(s.get("out")), "allin": False,
              "out": bool(s.get("out")),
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
    verdicts = iter(review["decisions"] if review else [])
    for a in rec["actions"]:
        if a["forced"]:
            continue
        deal(STREETS.index(a["street"]))
        put(a)
        frame(f"{STREET_DE[a['street']]}: {act_text(a, rec['seats'][a['seat']], bb)}", a["seat"])
        if rec["seats"][a["seat"]]["is_hero"]:
            d = next(verdicts, None)
            if d:
                frames[-1]["verdict"] = {"verdict": d["verdict"], "why": d["simple"]["why"]}
    deal(3)
    for s, r in zip(seats, rec["seats"]):
        s.update(invested=r["invested"], won=r["won"], stack=r["start_stack"] - r["invested"] + r["won"], street_invested=0,
                 hand_name=describe(r["hand_value"]) if r.get("hand_value") is not None else None)
    frame(f"Ende: {result_reason(rec)}", over=True, winners=real_winners(rec), showdown=rec["showdown"],
          line=result_line(rec), best=winning_cards(rec),
          runout=[card_str(c) for c in rec.get("runout") or []], pot=shown_pot([s["invested"] for s in rec["seats"]]))
    return frames
