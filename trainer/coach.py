"""Plain-German verdict for one hero decision, using only what hero could know.

Opponents' real cards are never read here: equity is estimated against a range
guessed from each opponent's actions, so the verdict can be shown mid-hand
without giving anything away and does not depend on how the cards fell.
"""
import random

from .bots import HAND_RANK, top_percent
from .cards import category, eval7, hand_class

CAT_DE = ["nur hohe Karte", "ein Paar", "zwei Paare", "Drilling", "Straße",
          "Flush", "Full House", "Vierling", "Straight Flush"]
ACT_DE = {"fold": "Fold", "check": "Check", "call": "Call", "raise": "Raise"}


def _range_of(seat, actions):
    """(share of starting hands, bet after the flop, called after the flop)"""
    raises_before = 0
    share, bet, called = 1.0, False, False
    for a in actions:
        if a.get("forced"):
            continue
        pre = a["street"] == "preflop"
        if a["seat"] == seat:
            if pre and a["type"] == "raise":
                share = 0.07 if raises_before else 0.18
            elif pre and a["type"] == "call":
                share = min(share, 0.25 if raises_before else 0.45)
            elif a["type"] in ("bet", "raise"):
                bet = True
            elif a["type"] == "call":
                called = True
        if pre and a["type"] == "raise":
            raises_before += 1
    return share, bet, called


def _connects(cards, board):
    """Did this hand hit the board: pair or better using a hole card, or a draw."""
    full = list(cards) + board
    if category(eval7(full)) > (category(eval7(board)) if len(board) == 5 else _board_cat(board)):
        return True
    if len(board) == 5:
        return False
    for s in range(4):
        if sum(c & 3 == s for c in full) >= 4 and any(c & 3 == s for c in cards):
            return True
    ranks = {c >> 2 for c in full}
    if 12 in ranks:
        ranks.add(-1)
    return any(len(ranks & set(range(lo, lo + 5))) >= 4 for lo in range(-1, 9))


def _board_cat(board):
    counts = sorted((sum(c >> 2 == r for c in board) for r in {c >> 2 for c in board}), reverse=True)
    if counts[0] >= 3:
        return 7 if counts[0] == 4 else 3
    if counts[0] == 2:
        return 2 if counts[1:2] == [2] else 1
    return 0


def estimate_equity(hero, board, ranges_, rng, n=400):
    """Hero's share of the pot against one guessed range per opponent."""
    known = set(hero) | set(board)
    rem = [c for c in range(52) if c not in known]
    pools = []
    for share, bet, called in ranges_:
        allowed = None if share >= 1 else top_percent(share * 100)
        keep_miss = 0.25 if bet else 0.4 if called else 1.0
        pools.append((allowed, keep_miss))
    total = 0.0
    for _ in range(n):
        deck = rem[:]
        rng.shuffle(deck)
        hands = []
        for allowed, keep_miss in pools:
            for _try in range(60):
                a, b = rng.sample(deck, 2)
                if allowed is not None and hand_class(a, b) not in allowed:
                    continue
                if keep_miss < 1 and board and not _connects((a, b), board) and rng.random() > keep_miss:
                    continue
                break
            deck.remove(a)
            deck.remove(b)
            hands.append([a, b])
        full = board + deck[:5 - len(board)]
        hv = eval7(list(hero) + full)
        ties = 1
        for h in hands:
            v = eval7(h + full)
            if v > hv:
                break
            if v == hv:
                ties += 1
        else:
            total += 1.0 / ties
    return total / n


def _res(verdict, why, best=None, tag=None, facts=()):
    return {"verdict": verdict, "why": why, "best": best, "tag": tag,
            "facts": [list(f) for f in facts]}


def preflop(hand, d, chosen, rec_act, sit, n_limp, bb):
    rank = HAND_RANK.get(hand, 168) + 1
    pct = max(1, round(100 * rank / 169))
    facts = [("Deine Hand", f"{hand}, Platz {rank} von 169"),
             ("Laut Starthand-Tabelle", "Check" if rec_act == "check" else ACT_DE[rec_act])]
    if d["to_call"]:
        need = d["to_call"] / (d["pot"] + d["to_call"])
        facts.append(("Mitgehen kostet", f"{d['to_call'] / bb:g} BB in einen Pot von {d['pot'] / bb:g} BB"))
        facts.append(("Nötige Gewinnchance", f"{need:.0%}"))
    strength = f"Deine Hand gehört zu den besten {pct} %." if pct <= 50 else "Deine Hand ist schwächer als der Durchschnitt."

    def r(v, why, best=None, tag=None):
        return _res(v, why, best, tag, facts)

    if chosen == rec_act or (chosen == "check" and rec_act == "fold"):
        if chosen == "raise" and d.get("to"):
            size = d["to"] / bb
            if sit in ("rfi", "limped") and not 2.0 <= size <= 4.5 + n_limp:
                return r("minor", "Erhöhen ist richtig, aber die Höhe ist ungewöhnlich.", "2 bis 3 BB")
        good = {"fold": "Zu schwach für diese Lage, weg damit.",
                "call": "Gut genug, um billig mitzugehen.",
                "raise": "Starke Hand, also Druck machen.",
                "check": "Du siehst die nächste Karte gratis."}
        return r("ok", good[chosen])
    if rec_act == "fold":
        if chosen == "fold":
            return r("ok", "Weglegen war in Ordnung.")
        return r("major", strength + " Damit verlierst du auf Dauer Chips.", "Fold", "too loose")
    if rec_act == "raise":
        if chosen == "fold":
            return r("major", "Diese Hand ist stark. Weglegen verschenkt Geld.", "Raise", "too tight")
        if chosen == "call" and sit in ("rfi", "limped"):
            return r("major", "Nicht nur mitgehen. Wenn du spielst, dann erhöhe.", "Raise", "limp")
        return r("minor", "Zu brav. Mit dieser Hand lohnt sich Erhöhen.", "Raise", "passive")
    if rec_act == "call":
        if chosen == "fold":
            return r("major", "Die Hand ist gut genug, um mitzugehen.", "Call", "too tight")
        return r("minor", "Erhöhen geht, Mitgehen ist hier aber besser.", "Call")
    if chosen == "fold":
        return r("major", "Nie folden, wenn Check nichts kostet.", "Check", "too tight")
    return r("minor", "Ohne gute Hand lieber gratis weiterschauen.", "Check")


def postflop(hero, d, chosen, actions, bb):
    vill = d["villains"]
    n = len(vill)
    board = d["board"]
    rng = random.Random(1000 * d["n_action"] + sum(hero) * 53 + sum(board))
    seen = actions[:d["n_action"]]
    eq = estimate_equity(hero, board, [_range_of(v["seat"], seen) for v in vill], rng)
    pot, tc, river = d["pot"], d["to_call"], d["street"] == "river"
    strong = 0.65 if n == 1 else 0.5 if n == 2 else 0.42
    facts = [("Du hast", CAT_DE[category(eval7(list(hero) + board))]),
             ("Gegner in der Hand", str(n)),
             ("Gewinnchance (geschätzt)", f"{eq:.0%}")]

    def r(v, why, best=None, tag=None):
        return _res(v, why, best, tag, facts)

    if tc > 0:
        need = tc / (pot + tc)
        ev = eq * (pot + tc) - tc
        facts.append(("Nötig zum Mitgehen", f"{need:.0%}"))
        facts.append(("Call bringt im Schnitt", f"{ev / bb:+.1f} BB"))
        chance = f"Du gewinnst etwa {eq:.0%}, nötig wären {need:.0%}."
        if chosen == "fold":
            if eq > need + 0.10:
                return r("major" if eq > 0.45 else "minor", chance + " Mitgehen hätte sich gelohnt.", "Call", "bad fold")
            return r("ok", "Zu teuer für deine Chancen. Gut weggelegt.")
        if chosen == "call":
            if eq < need - 0.05:
                return r("major" if eq < need - 0.15 else "minor", chance + " Das ist zu teuer.", "Fold", "bad call")
            if eq > max(0.75, strong) and not river:
                return r("minor", "Du liegst klar vorne. Erhöhen bringt mehr.", "Raise", "passive")
            return r("ok", chance + " Mitgehen lohnt sich.")
        if eq >= strong:
            return r("ok", "Du liegst wahrscheinlich vorne. Erhöhen ist richtig.")
        if eq < 0.3:
            if n > 1:
                return r("minor", "Bluff gegen mehrere Gegner klappt selten.", "Fold", "bluff")
            return r("note", "Das ist ein Bluff. Er lohnt nur, wenn der Gegner oft aufgibt.")
        return r("minor", "Deine Hand ist nur mittel. Erhöhen vertreibt vor allem schlechtere Hände.",
                 "Call" if eq >= need else "Fold", "thin raise")

    if chosen == "check":
        if eq > strong + (0.1 if not river else 0.05):
            return r("major" if eq > 0.85 and river else "minor",
                     f"Du liegst klar vorne ({eq:.0%}). Setz etwas, sonst verschenkst du Geld.",
                     "halben bis ganzen Pot setzen", "missed value")
        if eq < 0.3 and n == 1:
            return r("ok", "Schwache Hand, Check ist gut. Ein Bluff wäre möglich, wenn der Gegner vorsichtig spielt.")
        return r("ok", "Check ist hier richtig. Der Pot bleibt klein.")
    if chosen == "fold":
        return r("major", "Nie folden, wenn Check nichts kostet.", "Check", "too tight")
    size = ((d.get("to") or 0) - d["street_invested"]) / pot if pot else 0
    fold_needed = size / (1 + size)
    facts.append(("Dein Einsatz", f"{size:.0%} vom Pot"))
    if eq < 0.3:
        facts.append(("Als Bluff nötig: Gegner gibt auf", f"in {fold_needed:.0%} der Fälle"))
        if n > 1:
            return r("minor", f"Bluff gegen {n} Gegner klappt selten.", "Check", "bluff")
        return r("note", f"Das ist ein Bluff. Er lohnt, wenn der Gegner öfter als {fold_needed:.0%} aufgibt.")
    if eq >= strong:
        if size > 1.6:
            return r("minor", "Vorne bist du, aber so viel zahlt kaum jemand.", "halben bis ganzen Pot setzen", "overbet")
        return r("ok", f"Du liegst wahrscheinlich vorne ({eq:.0%}). Schlechtere Hände sollen zahlen.")
    if size > 0.8:
        return r("minor", "Für eine mittlere Hand ist das viel Geld.", "kleiner setzen oder Check", "overbet")
    return r("ok", "Mittelstarke Hand, kleiner Einsatz ist vertretbar. Check wäre auch gut.")
