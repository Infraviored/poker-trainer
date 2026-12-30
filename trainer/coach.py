"""Plain-German verdict for one hero decision, using only what hero could know.

Opponents' real cards are never read here: equity is estimated against a range
guessed from each opponent's actions, so the verdict can be shown mid-hand
without giving anything away and does not depend on how the cards fell.
"""
import random

from .bots import HAND_RANK, top_percent
from .cards import category, eval7, hand_class, num, on_board, percent
from .ranges import recommend

CAT_DE = ["nur hohe Karte", "ein Paar", "zwei Paare", "Drilling", "Straße",
          "Flush", "Full House", "Vierling", "Straight Flush"]
ACT_DE = {"fold": "Passen", "check": "Checken", "call": "Mitgehen", "raise": "Erhöhen"}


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


def _connects(cards, board, base_cat=None):
    """Did this hand hit the board: pair or better using a hole card, or a draw."""
    full = list(cards) + board
    if base_cat is None:
        base_cat = category(eval7(board)) if len(board) == 5 else _board_cat(board)
    if category(eval7(full)) > base_cat:
        return True
    if len(board) == 5:
        return False
    for s in range(4):
        if sum(c & 3 == s for c in full) >= 4 and any(c & 3 == s for c in cards):
            return True
    ranks = {c >> 2 for c in full}
    hole_ranks = {c >> 2 for c in cards}
    board_ranks = {c >> 2 for c in board}
    if 12 in ranks:
        ranks.add(-1)
    if 12 in hole_ranks:
        hole_ranks.add(-1)
    if 12 in board_ranks:
        board_ranks.add(-1)
    for lo in range(-1, 9):
        win = set(range(lo, lo + 5))
        got = len(ranks & win)
        if got >= 4 and got > len(board_ranks & win) and (hole_ranks & win):
            return True
    return False


def _board_cat(board):
    counts = sorted((sum(c >> 2 == r for c in board) for r in {c >> 2 for c in board}), reverse=True)
    if counts[0] >= 3:
        return 7 if counts[0] == 4 else 3
    if counts[0] == 2:
        return 2 if counts[1:2] == [2] else 1
    return 0


def _effective_pot(d, actions):
    """Pot size minus any uncallable excess above hero's all-in cap on this street."""
    pot = d["pot"]
    if not actions or not d["to_call"]:
        return pot
    hero_cap = d["street_invested"] + d["to_call"]
    street = d["street"]
    street_put = {}
    for a in actions:
        if a["street"] == street:
            seat = a["seat"]
            street_put[seat] = street_put.get(seat, 0) + a["amount"]
    excess = sum(put - hero_cap for put in street_put.values() if put > hero_cap)
    return max(0, pot - excess)


def estimate_equity(hero, board, ranges_, rng, n=400):
    """Hero's share of the pot against one guessed range per opponent."""
    known = set(hero) | set(board)
    rem = [c for c in range(52) if c not in known]
    n_rem = len(rem)
    base_cat = (category(eval7(board)) if len(board) == 5 else _board_cat(board)) if board else 0
    pools = []
    for share, bet, called in ranges_:
        allowed = None if share >= 1 else top_percent(share * 100)
        keep_miss = 0.25 if bet else 0.4 if called else 1.0
        combos = None
        if allowed is not None:
            combos = [(rem[i], rem[j]) for i in range(n_rem) for j in range(i + 1, n_rem)
                      if hand_class(rem[i], rem[j]) in allowed]
        pools.append((combos, keep_miss))
    need = 5 - len(board)
    hero_list = list(hero)
    total = 0.0
    for _ in range(n):
        used = set()
        hands = []
        for combos, keep_miss in pools:
            picked = fallback = None
            if combos:
                n_combos = len(combos)
                for _try in range(40):
                    a, b = combos[rng.randrange(n_combos)]
                    if a in used or b in used:
                        continue
                    fallback = (a, b)
                    if keep_miss < 1 and board and not _connects((a, b), board, base_cat) and rng.random() > keep_miss:
                        continue
                    picked = (a, b)
                    break
            else:
                for _try in range(40):
                    a = b = -1
                    while a == b or a in used or b in used:
                        a = rem[rng.randrange(n_rem)]
                        b = rem[rng.randrange(n_rem)]
                    fallback = (a, b)
                    if keep_miss < 1 and board and not _connects((a, b), board, base_cat) and rng.random() > keep_miss:
                        continue
                    picked = (a, b)
                    break
            if picked is None:
                picked = fallback
            if picked is None:
                a = b = -1
                while a == b or a in used or b in used:
                    a = rem[rng.randrange(n_rem)]
                    b = rem[rng.randrange(n_rem)]
                picked = (a, b)
            used.add(picked[0])
            used.add(picked[1])
            hands.append([picked[0], picked[1]])
        if need:
            avail = [c for c in rem if c not in used]
            full = board + rng.sample(avail, need)
        else:
            full = board
        hv = eval7(hero_list + full)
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


def act_label(d, chosen):
    """What the button said: a first bet is not a raise."""
    if chosen != "raise":
        return ACT_DE[chosen]
    if d.get("to") and d["to"] >= d["street_invested"] + d["stack"]:
        return "All-in"
    return "Setzen" if d.get("current_bet") == 0 else "Erhöhen"


def _res(verdict, why, best=None, tag=None, facts=(), explain=(), tags=()):
    """`why` is the verdict line, `explain` at most two short sentences, `facts` label/value, `tags` keywords."""
    return {"verdict": verdict, "why": why, "best": best, "tag": tag,
            "facts": [list(f) for f in facts], "explain": list(explain), "tags": list(tags)}


RANK_DE = dict(zip("23456789TJQKA", ["Zweien", "Dreien", "Vieren", "Fünfen", "Sechsen", "Siebenen",
                                     "Achten", "Neunen", "Zehnen", "Buben", "Damen", "Könige", "Asse"]))


def _cards_for(hand):
    """Two example cards for a class label like 'AKs'."""
    ranks = "23456789TJQKA"
    return [ranks.index(hand[0]) * 4, ranks.index(hand[1]) * 4 + (0 if hand.endswith("s") else 1)]


def _hand_tags(hand):
    """What makes this starting hand (169-class label like '66' or 'AKs') good or bad, as keywords."""
    ranks = "23456789TJQKA"
    hi, lo = ranks.index(hand[0]), ranks.index(hand[1])
    if hi == lo:
        return ["Paar auf der Hand", "Drilling möglich"]
    out = ["zwei hohe Karten" if lo >= ranks.index("T") else
           "hohe Karte, schwache Beikarte" if hi >= ranks.index("Q") else "niedrige Karten"]
    if hand.endswith("s"):
        out.append("gleiche Farbe: Flush möglich")
    if hi - lo == 1:
        out.append("benachbart: Straße möglich")
    return out


CARD_DE = dict(zip("23456789TJQKA", ["Zwei", "Drei", "Vier", "Fünf", "Sechs", "Sieben", "Acht", "Neun", "Zehn",
                                    "Bube", "Dame", "König", "Ass"]))


def _ahead_of(hand, share):
    """The hands a raiser with the top `share` of hands can have that beat this one badly, in words."""
    ranks = "23456789TJQKA"
    hi, lo = ranks.index(hand[0]), ranks.index(hand[1])
    if hi == lo:
        return ["höhere Paare"] if hi < 12 else []
    likely = {h[:2] for h in top_percent(share * 100)}
    out = [f"Paare ab {RANK_DE[hand[1]]}" if lo >= ranks.index("9") else "hohe Paare"]
    for card_, other in ((hi, lo), (lo, hi)):  # same card, better second card
        for better in range(12, other, -1):
            a, b = max(card_, better), min(card_, better)
            if a != b and ranks[a] + ranks[b] in likely:
                out.append(f"{CARD_DE[ranks[a]]}-{CARD_DE[ranks[b]]}")
    return out[:5]


def _raisers(actions):
    return [a for a in actions if a["street"] == "preflop" and a["type"] == "raise" and not a.get("forced")]


def _situation(sit, hero_pos, actions, positions):
    """The spot in a few words: own position and what happened before."""
    raises = _raisers(actions)
    if raises:
        who = raises[-1].get("name") or "ein Gegner"
        pos = positions.get(raises[-1]["seat"])
        text = f"{who}{f' ({pos})' if pos else ''} hat {'noch einmal ' if len(raises) > 1 else ''}erhöht"
    else:
        text = {"rfi": "noch niemand dabei", "limped": "andere nur mitgegangen"}.get(sit, "es wurde erhöht")
    return f"{hero_pos}: {text}" if hero_pos else text[0].upper() + text[1:]


def _why_move(rec_act, sit, to_call, hand, actions=()):
    """The one decisive reason for the recommended move, true for the rank of this hand."""
    rank = HAND_RANK.get(hand, 168) + 1
    top = rank <= TOP_RANK
    if rec_act == "raise":
        if sit == "rfi":
            return "Passen jetzt alle, gehören dir sofort die Blinds."
        if sit == "limped":
            if rank <= 40:
                return "Wer nur mitgeht, hat meist Schwächeres: Erhöhen holt Geld oder vertreibt Gegner."
            return "Deine Hand ist nur mittel, aber auf Druck geben einige gleich auf."
        if top:
            return "Deine Hand gehört zu den stärksten: Jetzt soll mehr Geld in den Pot."
        return "Keine der stärksten Hände: Erhöht wird, damit der Gegner oft gleich aufgibt."
    if rec_act == "call":
        if top:
            return "Nur mitgehen hält schwächere Hände im Spiel."
        return "Zum Erhöhen zu schwach, zum Wegwerfen zu gut."
    if rec_act == "check":
        return "Weiterschauen kostet nichts, für mehr Geld ist die Hand zu schwach."
    if rank <= 40:
        if not sit.startswith("vs_"):
            return "Aus dieser Position haben nach dir noch viele etwas Besseres."
        raises = _raisers(actions)
        ahead = _ahead_of(hand, 0.07 if len(raises) > 1 else 0.18) if raises else []
        if not ahead:
            return "Nach dieser Erhöhung haben die Gegner oft Besseres."
        listed = ahead[0] if len(ahead) == 1 else ", ".join(ahead[:-1]) + " und " + ahead[-1]
        return f"Gegen seine Erhöhung liegst du oft hinten: {listed}."
    return "Diese Hand trifft zu selten gut genug, um den Einsatz zurückzubringen."


TOP_RANK = 12  # ranks up to here (about AKo, TT) really are "the strongest"


def _suit_decides(hand, rec_act, spot):
    """One sentence when the chart says something else for the same two ranks suited/offsuit, else None."""
    if len(hand) != 3 or spot is None:
        return None
    hero_pos, sit, opener_pos, n_limp = spot
    suited = hand.endswith("s")
    other, _ = recommend(hand[:2] + ("o" if suited else "s"), hero_pos, sit, opener_pos, n_limp)
    if other == rec_act:
        return None
    if suited:
        return f"Nur weil beide gleichfarbig sind: ungleichfarbig wäre {ACT_DE[other]} richtig."
    return f"Nur weil die Farben verschieden sind: gleichfarbig wäre {ACT_DE[other]} richtig."


def preflop(hand, d, chosen, rec_act, sit, n_limp, bb, actions=None, positions=None, hero_pos=None, opener_pos=None):
    rank = HAND_RANK.get(hand, 168) + 1
    before = actions[:d["n_action"]] if actions is not None else []
    facts = [("Hand-Rang", f"{rank} von 169"),
             ("Lage", _situation(sit, hero_pos, before, positions or {}))]
    # "is the call worth it" is not the question when both the table and the player raise
    price = bool(d["to_call"]) and not (rec_act == "raise" and chosen == "raise")
    if price:
        pot_eff = _effective_pot(d, before if actions is not None else None)
        need = d["to_call"] / (pot_eff + d["to_call"])
        facts.append(("Mitgehen kostet", f"{num(d['to_call'] / bb)} bb in einen Pot von {num(pot_eff / bb)} bb"))
        facts.append(("Nötige Gewinnchance", percent(need)))

    n_opp = len(d.get("villains") or ())
    spot = (hero_pos, sit, opener_pos, n_limp) if hero_pos else None
    reason = _suit_decides(hand, rec_act, spot) or _why_move(rec_act, sit, d["to_call"], hand, before)
    close = rec_act in ("raise", "call") and rank > 12
    big = "minor" if close else "major"

    # one opponent left who raised: hand rank alone says nothing about the price, so compare the two chances
    eq = None
    if price and n_opp == 1:
        seat = d["villains"][0]["seat"]
        if any(a["seat"] == seat and a["type"] == "raise" and not a.get("forced") for a in before):
            eq = estimate_equity(_cards_for(hand), [], [_range_of(seat, before)], random.Random(rank), n=3000)
            # a number is only shown when it points the same way as the verdict (or the text weighs both)
            close_call = rec_act == "fold" and chosen == "call" and rank <= 85 and eq >= need
            if close_call:
                reason = "Ein Teil der Chance geht verloren, weil du oft vorher aufgeben musst."
            elif (rec_act == "fold") != (eq < need):
                eq = None
        if eq is not None:
            facts.append(("Deine Gewinnchance (geschätzt)", percent(eq)))

    explain = [reason]
    if close and (n_opp >= 5 or chosen == "fold"):
        explain.append("Knapp: Passen kostet fast nichts.")

    def r(v, why, best=None, tag=None):
        return {**_res(v, why, best, tag, facts, explain, _hand_tags(hand)), "act": act_label(d, chosen),
                "chart": ACT_DE[rec_act], "chance": None if eq is None else percent(eq)}

    if chosen == rec_act or (chosen == "check" and rec_act == "fold"):
        if chosen == "raise" and d.get("to"):
            size = d["to"] / bb
            is_allin = d["to"] >= d["street_invested"] + d["stack"]
            if sit in ("rfi", "limped") and not is_allin and not 2.0 <= size <= 4.5 + n_limp:
                return r("minor", "Erhöhen ist richtig, aber die Höhe ist ungewöhnlich.", "2 bis 3 bb")
            if rank > 6 and size > 30 and d["to"] > 5 * (d.get("current_bet") or 100):
                return r("major" if rank > 12 and size > 40 else "minor",
                         f"Erhöhen ja, aber nicht so hoch: Du riskierst {num((d['to'] - d['street_invested']) / bb)} bb, "
                         f"um {num(d['pot'] / bb)} bb zu gewinnen. Mitgehen dann nur noch bessere Hände.",
                         "viel kleiner erhöhen", "overbet")
        good = {"fold": "Für diese Lage nicht stark genug, weg damit.",
                "call": "Gut genug zum Mitgehen.",
                "raise": "Starke Hand, also Druck machen." if rank <= TOP_RANK else "Richtig, hier macht man Druck.",
                "check": "Du siehst die nächste Karte gratis."}
        return r("ok", good[chosen])
    if rec_act == "fold":
        if chosen == "fold":
            return r("ok", "Weglegen war in Ordnung.")
        if chosen == "call" and eq is not None and rank <= 85 and eq >= need:
            both = f"Deine Gewinnchance: etwa {percent(eq)}, nötig: {percent(need)}."
            if eq >= need + 0.07:
                return r("note", "Knapp, aber vertretbar. " + both)
            return r("minor", "Sehr knapp. " + both + " Weglegen ist etwas besser.", "Passen", "too loose")
        return r("major", "Für diese Lage ist die Hand nicht stark genug. Damit verlierst du auf Dauer Chips.",
                 "Passen", "too loose")
    if rec_act == "raise":
        if chosen == "fold":
            why = ("Die Hand ist gut genug zum Erhöhen. Weglegen ist etwas zu vorsichtig." if close
                   else "Diese Hand ist sehr stark. Weglegen verschenkt Geld.")
            return r(big, why, "Erhöhen", "too tight")
        if chosen == "call" and sit in ("rfi", "limped"):
            return r("major", "Nicht nur mitgehen. Wenn du spielst, dann erhöhe.", "Erhöhen", "limp")
        return r("minor", "Zu brav. Mit dieser Hand lohnt sich Erhöhen.", "Erhöhen", "passive")
    if rec_act == "call":
        if chosen == "fold":
            return r(big, "Die Hand ist gut genug, um mitzugehen.", "Mitgehen", "too tight")
        return r("minor", "Erhöhen geht, Mitgehen ist hier aber besser.", "Mitgehen")
    if chosen == "fold":
        return r("major", "Nie passen, wenn Checken nichts kostet.", "Checken", "too tight")
    return r("minor", "Ohne gute Hand lieber gratis weiterschauen.", "Checken")


def postflop(hero, d, chosen, actions, bb):
    vill = d["villains"]
    n = len(vill)
    board = d["board"]
    rng = random.Random(1000 * d["n_action"] + sum(hero) * 53 + sum(board))
    seen = actions[:d["n_action"]]
    eq = estimate_equity(hero, board, [_range_of(v["seat"], seen) for v in vill], rng)
    pot, tc, river = d["pot"], d["to_call"], d["street"] == "river"
    strong = 0.65 if n == 1 else 0.5 if n == 2 else 0.42
    made = category(eval7(list(hero) + board))
    shared = made > 0 and on_board(hero, board)
    facts = [("Du hast", CAT_DE[made] + (" (liegt auf dem Tisch)" if shared else "")),
             ("Gegner in der Hand", str(n)),
             ("Gewinnchance gegen diesen Einsatz (geschätzt)" if d.get("current_bet") else "Gewinnchance (geschätzt)", percent(eq))]
    def r(v, why, best=None, tag=None):
        bluff = chosen == "raise" and eq < 0.3
        if bluff:
            reason = "Ein Bluff gewinnt nur, wenn der Gegner aufgibt."
        elif tag == "too tight":
            reason = "Checken kostet nichts, und du kannst den Pot noch gewinnen."
        elif best is None and v != "ok":
            reason = None
        else:
            reason = {"Erhöhen": "Schlechtere Hände zahlen noch, und wer auf Straße oder Flush wartet, muss bezahlen.",
                      "halben bis ganzen Pot setzen": "Checkst du, sehen die Gegner die nächste Karte umsonst.",
                      "Mitgehen": "Du gewinnst öfter, als der Preis verlangt.",
                      "Passen": "Du gewinnst seltener, als der Preis verlangt.",
                      "Checken": "Es kostet nichts, und mit dieser Hand lohnt sich kein Einsatz.",
                      }.get(best or {"call": "Mitgehen", "fold": "Passen"}.get(chosen))
        shown = [f for f in facts if not (f[0] == "Dein Einsatz" and "Du riskierst" in why)]
        return {**_res(v, why, best, tag, shown, [reason] if reason else []),
                "act": act_label(d, chosen), "chance": percent(eq)}

    bet_word = "Setzen" if d.get("current_bet") == 0 else "Erhöhen"
    hand_text = ("nur die höchste Karte" if made == 0 else "nichts außer dem, was auf dem Tisch liegt" if shared
                 else CAT_DE[made])
    # what a bet or raise really puts at risk: nobody can call more than the biggest stack behind
    cost = max(0, (d.get("to") or 0) - d["street_invested"])
    cost = min(cost, tc + max((v.get("stack", cost) for v in vill), default=cost))
    size = max(0, cost - tc) / (pot + tc) if pot else 0
    fold_needed = cost / (pot + cost) if cost else 0
    price = f"Du riskierst {num(cost / bb)} bb, um {num(pot / bb)} bb zu gewinnen."

    if tc > 0:
        pot_eff = _effective_pot(d, seen)
        need = tc / (pot_eff + tc)
        ev = eq * (pot_eff + tc) - tc
        facts.append(("Mitgehen kostet", f"{num(tc / bb)} bb in einen Pot von {num(pot_eff / bb)} bb"))
        facts.append(("Nötig zum Mitgehen", percent(need)))
        facts.append(("Mitgehen bringt im Schnitt", ("+" if ev > 0 else "") + num(ev / bb) + " bb"))
        chance = f"Deine Gewinnchance: etwa {percent(eq)}, nötig: {percent(need)}."
        if chosen == "fold":
            if eq > max(0.75, strong) and d.get("legal", {}).get("raise", True):
                return r("major", f"Du lagst klar vorne ({percent(eq)}). Erhöhen wäre richtig gewesen.", "Erhöhen", "bad fold")
            if eq > need + 0.10:
                return r("major" if eq > 0.45 else "minor", chance + " Mitgehen hätte sich gelohnt.", "Mitgehen", "bad fold")
            if eq > need:
                return r("note", "Knapp. " + chance + " Weglegen ist vertretbar.")
            return r("ok", "Zu teuer für deine Chancen. Gut weggelegt.")
        if chosen == "call":
            if eq < need * 0.8 or eq < need - 0.05:
                return r("major" if eq < need - 0.15 or eq < need * 0.5 else "minor", chance + " Das ist zu teuer.",
                         "Passen", "bad call")
            can_raise = d.get("legal", {}).get("raise", True)
            if eq > max(0.75, strong) and not river and can_raise:
                return r("minor", "Du liegst klar vorne. Erhöhen bringt mehr.", "Erhöhen", "passive")
            if eq < need:
                return r("note", chance + " Etwas zu wenig, aber nur knapp.")
            return r("ok", chance + " Mitgehen lohnt sich.")
        other = "Mitgehen" if eq >= need else "Passen"
        facts.append(("Dein Einsatz", f"{num(cost / bb)} bb in {num(pot / bb)} bb"))
        if eq >= strong:
            return r("ok", "Du liegst wahrscheinlich vorne. Erhöhen ist richtig.")
        if eq < 0.3:
            facts.append(("Als Bluff nötig: Gegner gibt auf", f"in {percent(fold_needed)} der Fälle"))
            if size >= 2.5 or (n > 1 and size >= 1):
                return r("major", f"Riesen-Bluff: Du hast {hand_text}. {price}", other, "bluff")
            if n > 1:
                return r("minor", "Bluff gegen mehrere Gegner klappt selten.", other, "bluff")
            if size > 1.2:
                return r("minor", f"Sehr teurer Bluff. {price}", other, "bluff")
            return r("note", "Das ist ein Bluff. Er lohnt nur, wenn der Gegner oft aufgibt.")
        if size >= 2.5:
            return r("major", f"Viel zu groß: Du hast {hand_text}. {price}", other, "overbet")
        return r("minor", f"Du hast {hand_text}. Erhöhen vertreibt vor allem schlechtere Hände.", other, "thin raise")

    if chosen == "check":
        if eq > strong + (0.1 if not river else 0.05):
            return r("major" if eq > 0.85 and river else "minor",
                     f"Du liegst klar vorne ({percent(eq)}). Setz etwas, sonst verschenkst du Geld.",
                     "halben bis ganzen Pot setzen", "missed value")
        if eq < 0.3 and n == 1:
            return r("ok", "Schwache Hand, Checken ist gut. Ein Bluff wäre möglich, wenn der Gegner vorsichtig spielt.")
        return r("ok", "Checken ist hier richtig. Der Pot bleibt klein.")
    if chosen == "fold":
        return r("major", "Nie passen, wenn Checken nichts kostet.", "Checken", "too tight")
    facts.append(("Dein Einsatz", f"{num(cost / bb)} bb in {num(pot / bb)} bb ({percent(size)} vom Pot)"))
    smaller = "kleiner setzen oder checken"
    if eq < 0.3:
        facts.append(("Als Bluff nötig: Gegner gibt auf", f"in {percent(fold_needed)} der Fälle"))
        if size >= 2.5 or (n > 1 and size >= 1):
            return r("major", f"Riesen-Bluff: Du hast {hand_text}. {price}", "Checken", "bluff")
        if n > 1:
            return r("minor", f"Bluff gegen {n} Gegner klappt selten.", "Checken", "bluff")
        if size > 1.2:
            return r("minor", f"Sehr teurer Bluff. {price}", smaller, "bluff")
        return r("note", f"Das ist ein Bluff. Er lohnt, wenn der Gegner öfter als {percent(fold_needed)} aufgibt.")
    if eq >= strong:
        if size > 1.6:
            return r("minor", "Vorne bist du, aber so viel zahlt kaum jemand.", "halben bis ganzen Pot setzen", "overbet")
        return r("ok", f"Du liegst wahrscheinlich vorne ({percent(eq)}). Schlechtere Hände sollen zahlen.")
    if size >= 2.5:
        return r("major", f"Viel zu groß: Du hast {hand_text}. {price}", smaller, "overbet")
    if size > 0.8:
        return r("minor", f"Zu viel Geld: Du hast {hand_text}. {price}", smaller, "overbet")
    return r("ok", f"Du hast {hand_text}: Ein kleiner Einsatz ist vertretbar. Checken wäre auch gut.")
