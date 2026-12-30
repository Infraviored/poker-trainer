"""Plain-German verdict for one hero decision, using only what hero could know.

Opponents' real cards are never read here: equity is estimated against a range
guessed from each opponent's actions, so the verdict can be shown mid-hand
without giving anything away and does not depend on how the cards fell.
"""
import random

from .bots import HAND_RANK, top_percent
from .cards import category, eval7, hand_class, hand_words, num, on_board, percent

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


def _res(verdict, why, best=None, tag=None, facts=(), explain=()):
    return {"verdict": verdict, "why": why, "best": best, "tag": tag,
            "facts": [list(f) for f in facts], "explain": list(explain)}


RANK_DE = dict(zip("23456789TJQKA", ["Zweien", "Dreien", "Vieren", "Fünfen", "Sechsen", "Siebenen",
                                     "Achten", "Neunen", "Zehnen", "Buben", "Damen", "Könige", "Asse"]))


def _cards_for(hand):
    """Two example cards for a class label like 'AKs'."""
    ranks = "23456789TJQKA"
    return [ranks.index(hand[0]) * 4, ranks.index(hand[1]) * 4 + (0 if hand.endswith("s") else 1)]


def _explain_hand(hand):
    """What makes this starting hand (169-class label like '66' or 'AKs') good or bad."""
    ranks = "23456789TJQKA"
    hi, lo = ranks.index(hand[0]), ranks.index(hand[1])
    out = []
    if hi == lo:
        out.append(f"Du hast zwei {RANK_DE[hand[0]]}, also schon vor dem Flop ein Paar. "
                   "Wer kein Paar auf der Hand hat, muss erst eines treffen.")
        out.append("Etwa jedes achte Mal kommt auf dem Flop eine dritte dazu. "
                   "Dieser Drilling ist schwer zu sehen und gewinnt oft große Pötte.")
    else:
        if lo >= ranks.index("T"):
            out.append("Zwei hohe Karten: Triffst du ein Paar, ist es meist eines der besten.")
        elif hi >= ranks.index("Q"):
            out.append("Eine hohe Karte, aber die zweite ist schwach. "
                       "Triffst du die hohe, hat ein Gegner oft die bessere Beikarte.")
        else:
            out.append("Keine Bildkarte dabei: Selbst ein getroffenes Paar wird oft überboten.")
        if hand.endswith("s"):
            out.append("Beide haben dieselbe Farbe, ein Flush ist also möglich. Das hilft ein wenig.")
        if hi - lo == 1:
            out.append("Die Werte liegen direkt nebeneinander, eine Straße ist also möglich.")
    return out


def _explain_price(cost, pot, bb):
    need = cost / (pot + cost)
    return (f"Du zahlst {num(cost / bb)} bb, um an {num((pot + cost) / bb)} bb zu kommen. "
            f"Das lohnt sich nur, wenn du öfter als {percent(need)} gewinnst.")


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


def _raised_lead(hand, actions, positions):
    """Who raised from where, and which of their hands are ahead."""
    raises = [a for a in actions if a["street"] == "preflop" and a["type"] == "raise" and not a.get("forced")]
    if not raises:
        return "nach dieser Erhöhung haben die Gegner oft Besseres."
    last = raises[-1]
    pos = positions.get(last["seat"])
    where = {"UTG": "aus früher Position", "UTG+1": "aus früher Position", "MP": "aus mittlerer Position",
             "LJ": "aus mittlerer Position", "HJ": "aus mittlerer Position", "CO": "aus später Position",
             "BTN": "aus später Position", "SB": "aus den Blinds", "BB": "aus den Blinds"}.get(pos)
    who = last.get("name") or "ein Gegner"
    place = f" {where} ({pos})" if where else ""
    again = " noch einmal" if len(raises) > 1 else ""
    ahead = _ahead_of(hand, 0.07 if len(raises) > 1 else 0.18)
    text = f"{who} hat{place}{again} erhöht."
    if ahead:
        listed = ahead[0] if len(ahead) == 1 else ", ".join(ahead[:-1]) + " und " + ahead[-1]
        text += f" Dabei sind oft Hände, gegen die du hinten liegst: {listed}."
    return text


def _why_move(rec_act, sit, to_call, hand, actions=(), positions=None):
    """The reason for the recommended move, in one paragraph, true for the rank of this hand."""
    rank = HAND_RANK.get(hand, 168) + 1
    top = rank <= TOP_RANK
    if rec_act == "raise":
        if sit == "rfi":
            return ("Warum erhöhen? Legen alle weg, gehören dir sofort die Blinds. Wer mitgeht, "
                    "ist meist allein oder zu zweit, und du gibst den Ton an.")
        if sit == "limped":
            other = "mitgehst" if to_call else "checkst"
            lead = ("Die anderen sind nur billig mitgegangen und haben deshalb meist Schwächeres als du. "
                    "Erhöhst du, zahlen schlechtere Hände mehr ein oder geben auf" if rank <= 40 else
                    "Die anderen sind nur billig mitgegangen und haben oft nichts Starkes. Deine Hand ist selbst "
                    "nur mittel, aber wenn du Druck machst, geben einige gleich auf")
            return (f"Warum erhöhen? {lead}, und du hast weniger Gegner. Wenn du nur {other}, sehen alle die "
                    "nächsten Karten billig und können dich überholen.")
        if top:
            return ("Warum noch einmal erhöhen? Deine Hand gehört zu den stärksten. Meist hast du gerade "
                    "die beste, dann soll jetzt mehr Geld in den Pot.")
        hits = []
        if hand.endswith("s"):
            hits.append("einen Flush")
        if len(hand) == 3 and abs("23456789TJQKA".index(hand[0]) - "23456789TJQKA".index(hand[1])) <= 2:
            hits.append("eine Straße")
        later = f" Geht er mit, kannst du immer noch {' oder '.join(hits)} treffen." if hits else ""
        ace = " Dein Ass macht es außerdem unwahrscheinlicher, dass er zwei Asse hat." if "A" in hand else ""
        return (f"Warum noch einmal erhöhen? Deine Hand ist keine der stärksten (Platz {rank} von 169). "
                "Die Tabelle erhöht damit trotzdem, um Druck zu machen: Oft gibt der Gegner gleich auf und du "
                "gewinnst den Pot, ohne etwas treffen zu müssen." + later + ace)
    if rec_act == "call":
        if top:
            return ("Warum nur mitgehen? Die Hand ist stark. In dieser Lage rät die Tabelle trotzdem, nur "
                    "mitzugehen: So bleiben auch schwächere Hände der Gegner im Spiel.")
        return ("Warum nur mitgehen? Die Hand ist gut genug, um die nächsten Karten zu sehen, "
                "aber nicht stark genug, um mehr Geld zu riskieren.")
    if rec_act == "check":
        return ("Warum nur checken? Weiterschauen kostet nichts, und die Hand ist nicht stark genug, "
                "um freiwillig mehr Geld hineinzulegen.")
    if rank <= 40:
        seen = f"Warum weglegen? Die Hand sieht gut aus (Platz {rank} von 169), aber "
        if sit.startswith("vs_"):
            return seen + _raised_lead(hand, actions, positions or {})
        return seen + "aus dieser Position können nach dir noch viele etwas Besseres haben."
    return ("Warum weglegen? Mit dieser Hand triffst du zu selten so gut, dass du deinen Einsatz "
            "mit Gewinn zurückbekommst.")


TOP_RANK = 12  # ranks up to here (about AKo, TT) really are "the strongest"


def preflop(hand, d, chosen, rec_act, sit, n_limp, bb, actions=None, positions=None):
    rank = HAND_RANK.get(hand, 168) + 1
    pct = max(1, round(100 * rank / 169))
    facts = [("Deine Hand", f"{hand_words(hand)}, Platz {rank} von 169"),
             ("Laut Starthand-Tabelle", ACT_DE[rec_act])]
    if d["to_call"]:
        pot_eff = _effective_pot(d, actions[:d["n_action"]] if actions is not None else None)
        need = d["to_call"] / (pot_eff + d["to_call"])
        facts.append(("Mitgehen kostet", f"{num(d['to_call'] / bb)} bb in einen Pot von {num(pot_eff / bb)} bb"))
        facts.append(("Nötige Gewinnchance", percent(need)))

    n_opp = len(d.get("villains") or ())
    before = actions[:d["n_action"]] if actions is not None else []
    explain = [_why_move(rec_act, sit, d["to_call"], hand, before, positions)] + _explain_hand(hand)
    explain.append(f"Von 169 möglichen Starthänden sind {rank - 1} stärker als deine.")
    close = rec_act in ("raise", "call") and rank > 12
    if close and n_opp >= 5:
        explain.append(f"Es ist aber knapp: Noch {n_opp} Gegner können etwas Besseres haben. "
                       "Weglegen kostet dich hier nur wenig.")
    if d["to_call"]:
        explain.append(_explain_price(d["to_call"], pot_eff, bb))
    explain.append("Die Bewertung folgt einer Starthand-Tabelle. Sie ist eine Faustregel, keine exakte Rechnung.")
    big = "minor" if close else "major"

    # one opponent left who raised: hand rank alone says nothing about the price, so compare the two chances
    eq = None
    seen = actions[:d["n_action"]] if actions is not None else []
    if d["to_call"] and n_opp == 1:
        seat = d["villains"][0]["seat"]
        if any(a["seat"] == seat and a["type"] == "raise" and not a.get("forced") for a in seen):
            eq = estimate_equity(_cards_for(hand), [], [_range_of(seat, seen)], random.Random(rank), n=3000)
            # a number is only shown when it points the same way as the verdict (or the text weighs both)
            close_call = rec_act == "fold" and chosen == "call" and rank <= 85 and eq >= need
            if (rec_act == "fold") != (eq < need) and not close_call:
                eq = None
        if eq is not None:
            facts.insert(2, ("Deine Gewinnchance (geschätzt)", percent(eq)))
            explain.insert(len(explain) - 1,
                           f"Gegen die Hände, mit denen der Gegner erhöht, ist deine Gewinnchance etwa {percent(eq)}. "
                           f"Nötig sind {percent(need)}. Ein Teil davon geht verloren, weil du oft vorher aufgeben musst.")

    def r(v, why, best=None, tag=None):
        return {**_res(v, why, best, tag, facts, explain), "act": act_label(d, chosen),
                "chance": None if eq is None else percent(eq)}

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
    explain = []
    if made == 0:
        explain.append("Du hast noch nichts getroffen, nur deine höchste Karte zählt.")
    elif not shared:
        explain.append(f"Mit deinen Karten und dem Tisch hast du: {CAT_DE[made]}.")
    else:
        explain.append(f"Du hast zwar {CAT_DE[made]}, aber das liegt auf dem Tisch. Das haben alle.")
    explain.append(f"Die Gewinnchance ist eine Schätzung: 400 Mal werden den Gegnern Karten gegeben, "
                   f"die zu ihrem bisherigen Verhalten passen, und der Rest ausgeteilt. Deine Gewinnchance dabei: etwa {percent(eq)}.")
    if d.get("current_bet"):
        explain.append("Jemand hat gesetzt und hält deshalb meist etwas Gutes. Darum ist die Schätzung hier oft "
                       "niedriger als vor seinem Einsatz.")

    def r(v, why, best=None, tag=None):
        reason = {"Erhöhen": "Warum erhöhen? Du liegst vorne: Schlechtere Hände zahlen noch, und wer auf eine "
                           "Straße oder einen Flush wartet, muss für die nächste Karte bezahlen.",
                  "halben bis ganzen Pot setzen": "Warum setzen? Checkst du, zahlt niemand etwas, und die Gegner "
                                                  "sehen die nächste Karte umsonst.",
                  "Mitgehen": "Warum mitgehen? Du gewinnst öfter, als der Preis verlangt. Auf Dauer bleibt Geld übrig.",
                  "Passen": "Warum weglegen? Du gewinnst seltener, als der Preis verlangt. Auf Dauer verlierst du Geld.",
                  "Checken": "Warum checken? Es kostet nichts." if tag == "too tight" else
                             "Warum checken? Es kostet nichts, und mit dieser Hand lohnt sich kein Einsatz."}.get(best)
        if tag == "too tight":
            reason = "Warum nicht passen? Checken kostet nichts, und du kannst mit der nächsten Karte noch gewinnen."
        return {**_res(v, why, best, tag, facts, ([reason] if reason else []) + explain),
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
        explain.append(_explain_price(tc, pot_eff, bb))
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
        explain.append("Bluffen heißt: Du gewinnst vor allem, wenn der Gegner aufgibt. "
                       f"Bei diesem Einsatz muss er das öfter als in {percent(fold_needed)} der Fälle tun.")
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
