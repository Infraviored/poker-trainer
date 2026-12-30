"""The simple rules to memorise, and which of them fits one decision.

The rules themselves are written out in static/app.js. A rule is only highlighted when the trainer
accepts what it says for this very decision; otherwise one line says why this is an exception.
"""
from . import coach, ranges
from .cards import RANKS
from .rangemodel import kind

WORD = {"UTG": "Früh", "UTG+1": "Früh", "MP": "Mitte", "HJ": "Mitte", "CO": "Spät", "BTN": "Spät"}
BLIND = {"SB": "Small Blind", "BB": "Big Blind"}


def seat_word(pos, n_players, unopened=True):
    """'Mitte (MP)'. At a short table a seat counts by how many still act behind it, like the charts."""
    if pos == "SB" and unopened:
        return "Spät (SB)"
    if pos in BLIND:
        return f"{BLIND[pos]} ({pos})"
    return f"{WORD.get(ranges.chart_position(pos, n_players), pos)} ({pos})"


def _result(pos, n_players, unopened, hit=None, note=None):
    words = {p: seat_word(p, n_players, unopened=False) for p in (*WORD, *BLIND)}
    words[pos] = seat_word(pos, n_players, unopened)
    return {"seat": words[pos], "words": words, "hit": hit, "note": note}


def opening_rule(hand, word, unopened):
    """(rule, what it says) when nobody has raised. word: Früh | Mitte | Spät | a blind."""
    a, b = RANKS.index(hand[0]), RANKS.index(hand[1])
    pair, ace, king = a == b, hand[0] == "A", hand[0] == "K"
    if (pair and a >= RANKS.index("7")) or hand[:2] in ("AK", "AQ", "AJ", "KQ"):
        return "r1", "raise"
    if word in ("Mitte", "Spät") and hand[:2] in ("AT", "KJ"):
        return "r2", "raise"
    if word == "Spät" and unopened and ace and not pair and b >= RANKS.index("8"):
        return "r3", "raise"
    return "r4", "fold"


def _why_more(hand, pos, sit):
    """In a few words: why the chart plays a hand the simple rules fold."""
    if len(hand) == 2:
        return "auch ein kleines Paar lohnt sich, es kann ein Drilling werden"
    if pos == "BB":
        return "als Big Blind hast du schon eingezahlt"
    if hand.endswith("s"):
        return "gleiche Farbe, ein Flush ist möglich"
    if sit == "rfi" and pos in ("CO", "BTN", "SB"):
        return "so spät sind mehr Hände gut genug"
    return "die ausführliche Tabelle spielt hier mehr Hände"


def preflop(hand, pos, n_players, sit, opener_pos, n_limp, rec_act):
    """pos: the hero's seat; rec_act: what the chart says (the verdict is built on it)."""
    unopened = sit == "rfi"
    result = lambda hit=None, note=None: _result(pos, n_players, unopened, hit, note)  # noqa: E731
    edge = ranges.at_edge(hand, ranges.chart_position(pos, n_players), sit, opener_pos, n_limp)
    if sit not in ("rfi", "limped"):
        strong = (len(hand) == 2 and RANKS.index(hand[0]) >= RANKS.index("J")) or hand[:2] == "AK"
        if strong == (rec_act in ("call", "raise")):
            return result("vs")
        if strong:
            return result(note="Ausnahme: Nach so vielen Erhöhungen passt du besser.")
        also = " Passen wie in der Regel ist auch in Ordnung." if edge else ""
        return result(note=f"Ausnahme: {_why_more(hand, pos, sit)}.{also}")
    if pos == "SB" and sit == "limped" and edge:  # no rule marked: the fourth one says not to just call
        return result(note="Ausnahme: Im Small Blind gegen bloße Mitgeher ist bei dieser Hand alles in Ordnung, auch nur mitgehen.")
    word = seat_word(pos, n_players, unopened).split(" (")[0]
    rule, says = opening_rule(hand, word, unopened)
    if pos == "BB":
        if rule == "r1" and rec_act == "raise":
            return result("r1")
        extra = " Erhöhen wäre hier sogar gut." if rec_act == "raise" else ""
        return result(note="Ausnahme: Als Big Blind musst du nichts nachzahlen, du darfst gratis weiterschauen." + extra)
    if says == rec_act:
        return result(rule)
    if says == "raise":
        return result(note="Ausnahme: Hier passt du besser.")
    also = " Passen wie in der Regel ist auch in Ordnung." if edge else ""
    why = "andere sind schon mitgegangen, und du sitzt günstig" if sit == "limped" and pos == "SB" else _why_more(hand, pos, sit)
    return result(note=f"Ausnahme: {why}.{also}")


def postflop(hero, d, pos, n_players, verdict, actions, bb, styles=None):
    """verdict: what coach.postflop said about the action actually taken."""
    result = lambda hit=None, note=None: _result(pos, n_players, False, hit, note)  # noqa: E731
    k = kind(hero[0], hero[1], d["board"])
    if k == 1:
        return result(note="Ausnahme: Dir fehlt noch eine Karte zur Straße oder zum Flush, dafür gibt es keine einfache Regel.")
    if k == 2:
        return result(note="Ausnahme: Ein niedriges Paar liegt zwischen den Regeln.")
    facing = d["to_call"] > 0
    legal = d.get("legal") or {}
    if k >= 3:
        rule, move = "bet", "raise"
        if not legal.get("raise", True):
            return result(note="Ausnahme: Mehr setzen geht hier nicht.")
    else:
        rule, move = "nothing", "fold" if facing else "check"
    to = None
    if move == "raise":  # an ordinary size: two thirds of the pot
        to = int(d["street_invested"] + d["to_call"] + 0.66 * (d["pot"] + d["to_call"]))
        to = max(legal.get("min_raise_to") or 0, min(to, legal.get("max_raise_to") or to))
    graded = coach.postflop(hero, {**d, "chosen": move, "to": to}, move, actions, bb, styles)
    best = verdict.get("best")
    other = best and {"Erhöhen": "raise", "halben bis ganzen Pot setzen": "raise", "Mitgehen": "call",
                      "Passen": "fold", "Checken": "check"}.get(best, "check")
    if graded["verdict"] in ("ok", "close") and other in (None, move):
        return result(rule)
    if rule == "nothing":
        why = ("der Einsatz ist so klein, dass Mitgehen lohnt" if facing else "hier lohnt sich ein Einsatz")
    elif facing:
        why = "gegen diesen Einsatz ist deine Hand nicht stark genug zum Erhöhen"
    else:
        why = "gegen diese Gegner ist deine Hand dafür nicht stark genug"
    return result(note=f"Ausnahme: {why}.")
