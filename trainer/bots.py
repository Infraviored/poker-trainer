"""Bot opponents that play like people, not like an equity calculator.

Each style is a parameter set over one shared decision procedure:

Preflop: chart-driven (ranges.py), scaled per style. Human touches: limps,
over-limps, limp-traps, squeeze sizing, style-specific open and 3-bet sizes,
calling 3-bets with "pretty" hands, fish min-raises.

Postflop: the bot reads the spot the way a player does -
  * hand tier relative to the board (air / weak / medium / top pair /
    two pair+ / near-nuts) plus draws (flush, open-ended, gutshot, overcards)
  * board texture (dry / wet, high card, paired), scare cards
  * position (in position / out of position), who the aggressor is,
    number of opponents, bet size faced, stack-to-pot ratio
and then picks a line (c-bet, barrel, give up, check-raise, float, stab,
donk, slowplay, semi-bluff, thin value, call down, fold) with frequencies
from its style, random noise on sizing, and round-number bets.

Adaptation: bots share a TableMemory of what they have seen the hero do
(VPIP, PFR, 3-bet, fold to c-bet, showdown frequency) and bluff more
against a folder, value-bet thinner against a station, defend wider
against a 3-bettor.
"""
import json
import os
import random
from collections import Counter
from . import ranges
from .cards import equity_vs_random, hand_class, eval7, category, RANKS

_ORDER_FILE = os.path.join(os.path.dirname(__file__), "hand_order.json")


def _hand_order():
    """169 classes sorted strongest-first by equity vs one random hand."""
    if os.path.exists(_ORDER_FILE):
        with open(_ORDER_FILE) as f:
            return json.load(f)
    rng = random.Random(7)
    out = []
    for cls in ranges.ALL_CLASSES:
        r1 = RANKS.index(cls[0])
        r2 = RANKS.index(cls[1])
        if len(cls) == 2:
            cards = [r1 * 4 + 0, r2 * 4 + 1]
        elif cls[2] == "s":
            cards = [r1 * 4 + 0, r2 * 4 + 0]
        else:
            cards = [r1 * 4 + 0, r2 * 4 + 1]
        out.append((cls, equity_vs_random(cards, [], 1, n=600, rng=rng)))
    out.sort(key=lambda t: -t[1])
    order = [c for c, _ in out]
    with open(_ORDER_FILE, "w") as f:
        json.dump(order, f)
    return order


HAND_ORDER = _hand_order()
HAND_RANK = {c: i for i, c in enumerate(HAND_ORDER)}


def top_percent(pct):
    """Set of classes making up roughly the top pct% of combos."""
    out = set()
    total = 0
    for c in HAND_ORDER:
        out.add(c)
        total += ranges._COMBOS[c]
        if total / 1326.0 * 100 >= pct:
            break
    return out


# Frequencies are probabilities (0..1) for the named line in a typical spot.
# rfi_scale / three_bet_scale multiply the chart ranges; open_size / three_bet_size are in big blinds / x the open.
STYLES = {
    "tag": dict(label="Solide", rfi_scale=1.0, three_bet_scale=1.0, limp=0.0, open_size=(2.2, 2.8), trap_pf=0.0,
                cbet=0.72, barrel=0.55, bluff=0.22, semibluff=0.6, stab=0.4, thin=0.4, station=0.0, float=0.25,
                slowplay=0.15, checkraise=0.25, donk=0.03, minbet=0.0, overbet=0.05, river_bluff=0.3,
                fold_pressure=1.0, size_var=0.12, three_bet_size=(2.8, 3.3), shove_pf=0.0),
    "lag": dict(label="Druck", rfi_scale=1.5, three_bet_scale=1.8, limp=0.0, open_size=(2.5, 3.2), trap_pf=0.0,
                cbet=0.85, barrel=0.7, bluff=0.45, semibluff=0.8, stab=0.6, thin=0.55, station=0.1, float=0.45,
                slowplay=0.08, checkraise=0.35, donk=0.05, minbet=0.0, overbet=0.2, river_bluff=0.5,
                fold_pressure=0.85, size_var=0.2, three_bet_size=(2.8, 3.5), shove_pf=0.02),
    "theory": dict(label="Student", rfi_scale=1.15, three_bet_scale=1.4, limp=0.0, open_size=(2.3, 3.0), trap_pf=0.0,
                   cbet=0.7, barrel=0.6, bluff=0.4, semibluff=0.75, stab=0.5, thin=0.55, station=0.05, float=0.4,
                   slowplay=0.1, checkraise=0.35, donk=0.02, minbet=0.0, overbet=0.15, river_bluff=0.42,
                   fold_pressure=0.95, size_var=0.08, three_bet_size=(2.8, 3.3), shove_pf=0.02),
    "fish": dict(label="Fisch", rfi_scale=1.4, three_bet_scale=0.5, limp=0.6, open_size=(2.0, 2.3), trap_pf=0.35,
                 cbet=0.4, barrel=0.3, bluff=0.08, semibluff=0.3, stab=0.3, thin=0.65, station=0.55, float=0.45,
                 slowplay=0.35, checkraise=0.1, donk=0.3, minbet=0.4, overbet=0.03, river_bluff=0.12,
                 fold_pressure=0.7, size_var=0.3, three_bet_size=(2.0, 2.6), shove_pf=0.0),
    "station": dict(label="Mitgeher", rfi_scale=1.6, three_bet_scale=0.3, limp=0.7, open_size=(2.0, 2.5), trap_pf=0.2,
                    cbet=0.35, barrel=0.25, bluff=0.05, semibluff=0.25, stab=0.2, thin=0.5, station=0.85, float=0.6,
                    slowplay=0.3, checkraise=0.05, donk=0.2, minbet=0.35, overbet=0.02, river_bluff=0.08,
                    fold_pressure=0.55, size_var=0.3, three_bet_size=(2.0, 2.5), shove_pf=0.0),
    "gambler": dict(label="Zocker", rfi_scale=1.9, three_bet_scale=1.3, limp=0.4, open_size=(3.0, 4.5), trap_pf=0.1,
                    cbet=0.6, barrel=0.6, bluff=0.4, semibluff=0.95, stab=0.5, thin=0.6, station=0.5, float=0.55,
                    slowplay=0.1, checkraise=0.4, donk=0.3, minbet=0.1, overbet=0.3, river_bluff=0.35,
                    fold_pressure=0.6, size_var=0.4, three_bet_size=(2.5, 4.0), shove_pf=0.08),
    "maniac": dict(label="Wilder", rfi_scale=2.2, three_bet_scale=3.0, limp=0.0, open_size=(3.0, 4.0), trap_pf=0.0,
                   cbet=0.95, barrel=0.85, bluff=0.65, semibluff=0.9, stab=0.8, thin=0.7, station=0.35, float=0.5,
                   slowplay=0.0, checkraise=0.5, donk=0.25, minbet=0.0, overbet=0.35, river_bluff=0.6,
                   fold_pressure=0.6, size_var=0.35, three_bet_size=(3.0, 5.0), shove_pf=0.1),
    "nit": dict(label="Fels", rfi_scale=0.8, three_bet_scale=0.7, limp=0.0, open_size=(2.5, 3.0), trap_pf=0.3,
                cbet=0.55, barrel=0.35, bluff=0.05, semibluff=0.3, stab=0.15, thin=0.15, station=0.0, float=0.08,
                slowplay=0.3, checkraise=0.15, donk=0.02, minbet=0.0, overbet=0.0, river_bluff=0.05,
                fold_pressure=1.4, size_var=0.1, three_bet_size=(3.0, 3.5), shove_pf=0.0),
    "omc": dict(label="Opa", rfi_scale=0.7, three_bet_scale=0.3, limp=0.5, open_size=(3.0, 4.5), trap_pf=0.5,
                cbet=0.45, barrel=0.3, bluff=0.02, semibluff=0.2, stab=0.1, thin=0.1, station=0.2, float=0.1,
                slowplay=0.35, checkraise=0.1, donk=0.1, minbet=0.1, overbet=0.0, river_bluff=0.02,
                fold_pressure=1.3, size_var=0.15, three_bet_size=(3.0, 4.0), shove_pf=0.0),
}

# What each type does and how to beat it, in plain German: shown on the info button of a seat and in Settings.
# Every claim has to match the numbers in STYLES and the decision code of Bot below.
STYLE_INFO = {
    "tag": dict(desc="Guter Stammspieler: spielt ausgewählte Hände und spielt sie mit Druck.",
                acts=["Spielt am Anfang etwa die Hände aus der Starthand-Tabelle, nicht mehr.",
                      "Wenn er als Erster Geld bringt, erhöht er, statt nur mitzugehen.",
                      "Hat er am Anfang erhöht, setzt er nach den ersten drei offenen Karten meist gleich wieder, auch ohne etwas getroffen zu haben.",
                      "Blufft ab und zu und gibt schwache Hände gegen Einsätze auf."],
                exploit="Erhöht er erst spät (bei der vierten oder fünften offenen Karte), hat er meist etwas Gutes: Leg mittlere Hände weg. Ohne gute Hand keine großen Töpfe mit ihm spielen."),
    "lag": dict(desc="Spielt viele Hände und macht ständig Druck.",
                acts=["Spielt deutlich mehr Hände als die Tabelle und erhöht oft noch einmal.",
                      "Hat er erhöht, setzt er bei den nächsten offenen Karten fast immer wieder, oft noch bei der vierten.",
                      "Blufft häufig, auch auf der letzten Karte."],
                exploit="Spiel selbst weniger Hände und lass ihn setzen. Mit dem höchsten Paar (deine Karte passt zur höchsten Tischkarte) kannst du meist mitgehen. Nicht versuchen, ihn wegzubluffen."),
    "theory": dict(desc="Mathe-Student: spielt ausgewogen nach Lehrbuch und ist schwer zu durchschauen.",
                   acts=["Spielt etwas mehr Hände als die Tabelle und erhöht öfter noch einmal.",
                         "Setzt mal mit guten Händen, mal als Bluff, auch auf der letzten Karte.",
                         "Seine Einsatzhöhen verraten wenig."],
                   exploit="Spiel solide nach der Tabelle. Auf der letzten Karte darfst du mit ordentlichen Händen öfter mitgehen, weil er auch blufft. Mit mittleren Händen den Pot klein halten."),
    "fish": dict(desc="Anfänger-Typ: geht billig mit, will viele Karten sehen und blufft fast nie.",
                 acts=["Geht am Anfang oft nur mit, statt zu erhöhen, auch mit schwachen Karten.",
                       "Bleibt mit Paaren und halben Blättern (es fehlt eine Karte zu Straße oder Flush) lange dabei.",
                       "Setzt oft winzig kleine Beträge.",
                       "Hat er Asse oder Könige, geht er manchmal erst nur mit."],
                 exploit="Erhöhe, wenn er nur mitgeht. Mit guten Händen nach jeder neuen offenen Karte setzen, er bezahlt. Nicht bluffen. Setzt oder erhöht er groß, hat er meist wirklich etwas."),
    "station": dict(desc="Geht fast immer mit, sobald er irgendetwas hat.",
                    acts=["Spielt am Anfang sehr viele Hände und geht meist nur mit.",
                          "Mit einem Paar gibt er selten auf, besonders nach den ersten drei offenen Karten.",
                          "Sobald Karten offen liegen, erhöht er fast nur mit sehr starken Händen.",
                          "Blufft so gut wie nie."],
                    exploit="Nie bluffen. Mit guten Händen jede Runde setzen, ruhig groß. Erhöht er, hat er etwas Starkes: Leg mittlere Hände weg."),
    "gambler": dict(desc="Spieler aus Lust am Risiko: große Einsätze, jagt jeder Chance nach.",
                    acts=["Spielt sehr viele Hände und erhöht am Anfang groß.",
                          "Setzt mit halben Blättern (Straße oder Flush fehlt noch) fast immer.",
                          "Setzt öfter mehr, als im Pot liegt, und geht manchmal All-in, bevor eine Karte offen liegt.",
                          "Gibt selten auf."],
                    exploit="Warte auf gute Hände und geh dann mit, er bezahlt dich. Bluffen bringt wenig, weil er selten passt."),
    "maniac": dict(desc="Der Wildeste: erhöht und blufft ununterbrochen.",
                   acts=["Spielt mehr als doppelt so viele Hände wie die Tabelle.",
                         "Erhöht sehr oft noch einmal. Hat er erhöht, setzt er bei den nächsten offenen Karten fast immer wieder.",
                         "Blufft öfter als jeder andere, oft mit großen Beträgen, und geht manchmal einfach All-in."],
                   exploit="Spiel wenige, gute Hände. Lass ihn setzen und geh mit ordentlichen Händen mit. Mit sehr starken Händen erhöhen. Nicht bluffen."),
    "nit": dict(desc="Sehr vorsichtig: spielt nur gute Karten.",
                acts=["Spielt weniger Hände als die Tabelle.",
                      "Blufft fast nie und gibt bei Druck schnell auf.",
                      "Hat er Asse oder Könige, geht er manchmal erst nur mit."],
                exploit="Nimm ihm die Blinds (die Pflichteinsätze) mit Erhöhungen ab. Setzt oder erhöht er selbst, leg alles weg, was nicht stark ist."),
    "omc": dict(desc="Alter Herr mit viel Geduld: wartet auf sehr gute Karten.",
                acts=["Spielt wenige Hände und geht oft nur billig mit.",
                      "Erhöht er am Anfang, dann mit einem großen Betrag.",
                      "Blufft praktisch nie und setzt mittlere Hände selten.",
                      "Asse oder Könige versteckt er oft, indem er erst nur mitgeht."],
                exploit="Erhöhe gegen seine billigen Einstiege. Setzt oder erhöht er groß, hat er es: Passen."),
}

# Per-seat tuning knobs exposed in Settings (key in STYLES, user label, min, max, step, what it does).
KNOBS = [
    dict(key="rfi_scale", label="Lockerheit vor dem Flop", min=0.4, max=2.5, step=0.05, hint="mal so viele Eröffnungshände wie in der Tabelle (1 = Tabelle)"),
    dict(key="three_bet_scale", label="Nachsteigern (3-Bet)", min=0.2, max=3.0, step=0.05, hint="wie oft er eine Erhöhung noch einmal erhöht"),
    dict(key="limp", label="Billig mitgehen", min=0.0, max=0.9, step=0.05, hint="wie oft er mitgeht statt zu erhöhen"),
    dict(key="trap_pf", label="Falle mit AA/KK", min=0.0, max=0.7, step=0.05, hint="geht mit starken Paaren erst mit und erhöht dann"),
    dict(key="cbet", label="Flop weitersetzen", min=0.0, max=1.0, step=0.05, hint="wie oft er nach seiner Erhöhung auf dem Flop setzt"),
    dict(key="barrel", label="Turn weitersetzen", min=0.0, max=1.0, step=0.05, hint="wie oft er auf dem Turn noch einmal setzt"),
    dict(key="bluff", label="Bluffs", min=0.0, max=0.8, step=0.05, hint="Bluffs beim Setzen und Erhöhen"),
    dict(key="river_bluff", label="Bluffs am River", min=0.0, max=0.8, step=0.05, hint="setzt auf dem River ohne etwas"),
    dict(key="station", label="Geht immer mit", min=0.0, max=0.9, step=0.05, hint="geht auch mit schwachen Händen mit"),
    dict(key="fold_pressure", label="Gibt bei Druck auf", min=0.5, max=1.6, step=0.05, hint=">1 passt öfter als richtig, <1 seltener"),
    dict(key="thin", label="Dünn auf Wert setzen", min=0.0, max=1.0, step=0.05, hint="setzt mittlere Hände, damit schlechtere zahlen"),
    dict(key="slowplay", label="Stark, aber leise", min=0.0, max=0.6, step=0.05, hint="checkt sehr starke Hände"),
    dict(key="overbet", label="Mehr als den Pot", min=0.0, max=0.5, step=0.05, hint="setzt mehr als im Pot liegt"),
    dict(key="minbet", label="Mini-Einsätze", min=0.0, max=0.6, step=0.05, hint="winzige Einsätze"),
]
KNOB_KEYS = {k["key"]: k for k in KNOBS}


def clean_overrides(params):
    """Validate user knob overrides: only known keys, clamped to the knob's range."""
    out = {}
    for k, v in (params or {}).items():
        kn = KNOB_KEYS.get(k)
        if not kn:
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        out[k] = round(max(kn["min"], min(kn["max"], v)), 3)
    return out


PREMIUM = {"AA", "KK", "QQ", "AKs"}


class TableMemory:
    """What the table has noticed about the hero this session (decayed counts,
    blended with population priors so a few hands don't swing it)."""
    KEYS = ["vpip", "pfr", "3bet_opp", "3bet", "cbet_opp", "cbet", "fcb_opp", "fcb", "saw_flop", "wtsd", "wsd",
            "faced_3bet", "fold_to_3bet"]
    PRIORS = {"vpip": 0.25, "pfr": 0.18, "three_bet": 0.07, "fold_cbet": 0.45, "wtsd": 0.28, "fold_3bet": 0.55,
              "cbet": 0.6, "wsd": 0.5}

    def __init__(self, decay=0.985):
        self.decay = decay
        self.c = {k: 0.0 for k in self.KEYS}
        self.c["hands"] = 0.0
        self.seat = {}  # idx -> hands / vpip / pfr / agg (bets+raises) for every player, hero included

    def observe(self, flags, rec=None):
        """flags = analysis.hand_flags(record); rec = the hand record (per-seat tendencies)."""
        for k in self.c:
            self.c[k] *= self.decay
        self.c["hands"] += 1
        for k in self.KEYS:
            self.c[k] += float(bool(flags.get(k)))
        if rec:
            acts = [a for a in rec["actions"] if not a["forced"]]
            for st in rec["seats"]:
                if st.get("out"):
                    continue
                i = st["idx"]
                d = self.seat.setdefault(i, {"hands": 0.0, "vpip": 0.0, "pfr": 0.0, "agg": 0.0})
                for k in d:
                    d[k] *= self.decay
                d["hands"] += 1
                mine = [a for a in acts if a["seat"] == i]
                pre = [a for a in mine if a["street"] == "preflop"]
                d["vpip"] += float(any(a["type"] in ("call", "raise") for a in pre))
                d["pfr"] += float(any(a["type"] == "raise" for a in pre))
                d["agg"] += sum(1 for a in mine if a["type"] in ("raise", "bet"))

    def aggression(self, idx):
        """Aggressive actions per hand (~0.3 solid, ~1.0+ maniac), blended with a prior."""
        d = self.seat.get(idx)
        if not d:
            return 0.4
        return (d["agg"] + 0.4 * 8) / (d["hands"] + 8)

    def looseness(self, idx):
        d = self.seat.get(idx)
        if not d:
            return 0.25
        return (d["vpip"] + 0.25 * 8) / (d["hands"] + 8)

    def _rate(self, num, den, prior, prior_n=12.0):
        return (self.c[num] + prior * prior_n) / (self.c[den] + prior_n)

    def read(self):
        return {
            "hands": int(round(self.c["hands"])),
            "vpip": self._rate("vpip", "hands", self.PRIORS["vpip"]),
            "pfr": self._rate("pfr", "hands", self.PRIORS["pfr"]),
            "three_bet": self._rate("3bet", "3bet_opp", self.PRIORS["three_bet"], 8),
            "fold_cbet": self._rate("fcb", "fcb_opp", self.PRIORS["fold_cbet"], 8),
            "cbet": self._rate("cbet", "cbet_opp", self.PRIORS["cbet"], 8),
            "wtsd": self._rate("wtsd", "saw_flop", self.PRIORS["wtsd"], 10),
            "wsd": self._rate("wsd", "wtsd", self.PRIORS["wsd"], 8),
            "fold_3bet": self._rate("fold_to_3bet", "faced_3bet", self.PRIORS["fold_3bet"], 6),
        }

    def labels(self):
        """Short human labels for the UI."""
        r = self.read()
        out = []
        if r["hands"] < 8:
            return ["beobachtet dich noch (braucht etwa 8 Hände)"]
        out.append("spielst viele Hände" if r["vpip"] > 0.33 else "spielst wenige Hände" if r["vpip"] < 0.18 else "spielst normal viele Hände")
        out.append("erhöhst vor dem Flop oft" if r["pfr"] > 0.8 * r["vpip"] and r["pfr"] > 0.15 else "gehst vor dem Flop meist nur mit" if r["pfr"] < 0.5 * r["vpip"] else "vor dem Flop ausgewogen")
        if r["three_bet"] > 0.11:
            out.append("steigerst oft nach → sie halten öfter dagegen")
        elif r["three_bet"] < 0.04:
            out.append("steigerst selten nach → sie nehmen es dann ernst")
        if r["fold_cbet"] > 0.58:
            out.append("passt oft auf dem Flop → sie bluffen dich öfter")
        elif r["fold_cbet"] < 0.32:
            out.append("gehst auf dem Flop oft mit → sie bluffen weniger und setzen auch mittlere Hände")
        if r["wtsd"] > 0.36:
            out.append("gehst oft bis zum Aufdecken → weniger Bluffs gegen dich")
        elif r["wtsd"] < 0.2:
            out.append("gibst oft vor dem Aufdecken auf → sie setzen öfter weiter")
        return out


class Bot:
    def __init__(self, style="tag", rng=None, memory=None, overrides=None):
        self.style = style
        self.p = dict(STYLES[style])
        self.p.update(clean_overrides(overrides))
        self.rng = rng or random.Random()
        self.memory = memory

    # --------------------------------------------------------- helpers
    def _scaled(self, base_set, scale):
        if scale == 1.0:
            return base_set
        pct = ranges.range_percent(base_set) * scale
        if scale > 1.0:
            return base_set | top_percent(pct)
        return base_set & top_percent(pct)

    def _round(self, chips, bb):
        """People bet round numbers."""
        x = chips / bb
        if x < 10:
            x = round(x * 2) / 2
        elif x < 40:
            x = round(x)
        else:
            x = round(x / 5) * 5
        return int(max(x, 0.5) * bb)

    def _commit(self, seat, to):
        """If a bet leaves a tiny stack behind, just shove."""
        total = seat.stack + seat.street_invested
        if to >= total * 0.7:
            return total
        return to

    def _bet(self, game, seat, frac, street=None):
        """Bet `frac` of pot (with human noise, min-bets, overbets). Returns raise-to."""
        p = self.p
        pot = game.pot_total()
        street = game.street if street is None else street
        frac = frac * max(0.3, 1 + self.rng.gauss(0, p["size_var"]))
        r = self.rng.random()
        if p["minbet"] and r < p["minbet"]:
            amt = max(game.bb, pot * 0.25)
        elif p["overbet"] and street >= 2 and r < p["overbet"]:
            amt = pot * self.rng.uniform(1.2, 2.0)
        else:
            amt = pot * min(frac, 2.5)
        amt = max(amt, game.bb)
        to = self._round(seat.street_invested + amt, game.bb)
        return self._commit(seat, to)

    def _raise(self, game, seat, mult=None):
        """Raise over a bet: mult x the bet (people click 2.5-3.5x), sometimes pot-sized."""
        cb = game.current_bet
        tc = game.to_call(seat)
        pot = game.pot_total()
        if mult is None:
            mult = self.rng.uniform(2.4, 3.4)
        to = cb * mult
        if self.rng.random() < 0.35:
            to = seat.street_invested + tc + (pot + tc)  # pot-sized raise
        to = max(to, game.min_raise_to(seat))
        to = self._round(to, game.bb)
        return self._commit(seat, to)

    def _adjust(self, game, seat):
        """Exploitative multipliers from table memory.
        bluff: how much to bluff the players left in the hand (less vs stations)
        thin:  how thin to value bet (thinner vs loose players)
        defend: how wide to continue vs the current raiser (wider vs a maniac)
        call:  how much to call down the current bettor (more vs a maniac, less vs a nit)"""
        adj = {"bluff": 1.0, "thin": 1.0, "defend": 1.0, "call": 1.0}
        m = self.memory
        if m is None:
            return adj
        live = [o for o in game.seats if not o.folded and o is not seat]
        if live:
            loosest = max(m.looseness(o.idx) for o in live)
            adj["bluff"] *= 1.0 if loosest < 0.3 else 0.8 if loosest < 0.4 else 0.6
            if loosest > 0.35:
                adj["thin"] *= 1.2
        agg_idx = game.last_aggressor
        if agg_idx is not None and agg_idx != seat.idx:
            va = m.aggression(agg_idx)
            adj["call"] = max(0.8, min(1.4, 0.75 + 0.8 * va))      # ~1.0 vs a solid player
            adj["defend"] = max(0.7, min(1.5, 0.65 + 1.0 * va))
            adj["bluff"] /= adj["call"]  # frequent bettors don't fold to raises
        hero = game.seats[0]
        if hero.folded or hero is seat:
            return adj
        r = m.read()
        if r["hands"] < 8:
            return adj
        adj["bluff"] *= max(0.5, min(1.6, 0.5 + r["fold_cbet"] / 0.45 * 0.5))
        if r["wtsd"] > 0.35:
            adj["bluff"] *= 0.75
            adj["thin"] *= 1.3
        elif r["wtsd"] < 0.2:
            adj["bluff"] *= 1.2
            adj["thin"] *= 0.85
        if r["three_bet"] > 0.11:
            adj["defend"] *= 1.3
        elif r["three_bet"] < 0.04:
            adj["defend"] *= 0.8
        return adj

    # --------------------------------------------------------- preflop
    def _callers_after_last_raise(self, game):
        pre = [a for a in game.actions if a["street"] == "preflop" and not a["forced"]]
        n = 0
        for a in pre:
            if a["type"] == "raise":
                n = 0
            elif a["type"] == "call":
                n += 1
        return n

    def _preflop(self, game, seat):
        hand = hand_class(*seat.cards)
        sit, opener_pos, n_limp = ranges.classify_preflop(
            game.actions, seat.idx, lambda i: game.seats[i].position)
        r_set, c_set, default, _ = ranges.situation_ranges(
            ranges.chart_position(seat.position, game.record["n_players"]), sit, opener_pos, n_limp)
        p = self.p
        bb = game.bb
        pos = seat.position
        rng = self.rng
        adj = self._adjust(game, seat)
        open_spot = sit in ("rfi", "limped")
        r_set = self._scaled(r_set, p["rfi_scale"] if open_spot else p["three_bet_scale"] * adj["defend"])
        c_set = self._scaled(c_set, p["rfi_scale"] * (adj["defend"] if sit in ("vs_3bet", "vs_4bet+") else 1.0))
        rr = rng.random()
        cb = game.current_bet
        total = seat.stack + seat.street_invested
        callers = self._callers_after_last_raise(game)
        if hand in r_set:
            if open_spot:
                if hand in PREMIUM and p["trap_pf"] and rr < p["trap_pf"]:
                    return "call", 0  # limp-trap
                if p["limp"] and rr < p["limp"] and hand not in PREMIUM:
                    return "call", 0
                lo, hi = p["open_size"]
                size = rng.uniform(lo, hi) + n_limp * (0.5 if p["limp"] >= 0.4 else 1.0)  # limpers size small
                if pos == "SB":
                    size += 0.5
                return "raise", self._commit(seat, self._round(size * bb, bb))
            if sit == "vs_open":
                if p["shove_pf"] and rr < p["shove_pf"]:
                    return "raise", total
                lo3, hi3 = p["three_bet_size"]
                mult = rng.uniform(lo3, hi3)
                if pos in ("SB", "BB"):
                    mult += 0.5  # out of position: bigger
                mult += callers * 1.0  # squeeze: one extra open per caller
                return "raise", self._commit(seat, self._round(cb * mult, bb))
            if sit == "vs_3bet":
                if p["shove_pf"] and rr < p["shove_pf"] * 4:
                    return "raise", total
                to = self._round(cb * rng.uniform(2.2, 2.6), bb)
                if to > total * 0.35:
                    to = total
                return "raise", self._commit(seat, to)
            return "raise", total
        limped = seat.street_invested > 0 and sit == "vs_open" and pos not in ("SB", "BB")
        if limped and cb <= 6 * bb and (hand[0] == hand[1] or hand in self._scaled(c_set, 1.8)):
            return "call", 0  # already limped: people call one raise with the hand they limped
        if hand in c_set:
            if sit == "vs_3bet" and p["fold_pressure"] > 1.0 and rr < (p["fold_pressure"] - 1.0):
                return "fold", 0  # nit gives up marginal 3-bet calls
            if sit == "vs_open" and p["minbet"] >= 0.2 and hand in PREMIUM:
                return "raise", self._round(cb * 2.0, bb)  # min-bettors min-3bet with the nuts
            return "call", 0
        if p["station"] and sit != "vs_4bet+":
            loose = p["station"] * (0.35 if sit == "vs_open" else 0.15)
            if rr < loose and HAND_RANK.get(hand, 168) < 120:
                return "call", 0
        if default == "check":
            return "check", 0
        if open_spot and p["limp"] and rr < p["limp"] * 0.5 and HAND_RANK.get(hand, 168) < 110:
            return "call", 0  # over-limp with something playable
        return "fold", 0

    # --------------------------------------------------------- reading the spot
    def _draws(self, cards, board):
        """(outs, flush_draw, nut_flush_draw, straight_ranks) for cards on board (3-4 cards)."""
        if len(board) >= 5:
            return 0, False, False, 0
        allc = list(cards) + list(board)
        suits = Counter(c & 3 for c in allc)
        fd = False
        nut_fd = False
        for s, n in suits.items():
            if n == 4 and any((c & 3) == s for c in cards):
                fd = True
                hole_s = [c >> 2 for c in cards if (c & 3) == s]
                board_s = [c >> 2 for c in board if (c & 3) == s]
                nut_fd = 12 in hole_s or (11 in hole_s and 12 in board_s)
        cat_now = category(eval7(allc))
        straight_ranks = 0
        if cat_now < 4:
            known = set(allc)
            for r in range(13):
                # pick a suit that does not complete a flush
                s = min(range(4), key=lambda x: suits.get(x, 0))
                c = r * 4 + s
                if c in known:
                    continue
                if category(eval7(allc + [c])) == 4:
                    straight_ranks += 1
        outs = (9 if fd else 0) + (8 if straight_ranks >= 2 else 4 if straight_ranks == 1 else 0)
        if fd and straight_ranks:
            outs -= 2  # overlap
        return outs, fd, nut_fd, straight_ranks

    def _features(self, game, seat):
        board = game.board
        cards = seat.cards
        hr = sorted((c >> 2 for c in cards), reverse=True)
        br = [c >> 2 for c in board]
        bs = [c & 3 for c in board]
        bc = Counter(br)
        btop = max(br)
        bsorted = sorted(set(br), reverse=True)
        second = bsorted[1] if len(bsorted) > 1 else -1
        value = eval7(list(cards) + list(board))
        cat = category(value)
        pocket = hr[0] == hr[1]
        paired_board = max(bc.values()) >= 2
        matched = [r for r in hr if bc.get(r, 0) >= 1]
        board_cat = category(eval7(board)) if len(board) == 5 else -1

        def pair_tier(pr, kicker):
            if pr == btop:
                return 3 if (kicker >= 8 or kicker == pr) else 2
            if pr == second:
                return 2
            return 1

        tier = 0
        if board_cat >= 0 and board_cat >= cat and cat >= 2:
            tier = 1  # playing the board
        elif cat >= 6:
            tier = 5
        elif cat == 5:
            allc = list(cards) + list(board)
            fsuit = Counter(c & 3 for c in allc).most_common(1)[0][0]
            hole_s = [c >> 2 for c in cards if (c & 3) == fsuit]
            tier = 5 if (12 in hole_s or (11 in hole_s and 12 in [c >> 2 for c in board if (c & 3) == fsuit])) else 4
            if not hole_s:
                tier = 1
        elif cat == 4:
            tier = 4
        elif cat == 3:
            if pocket:
                tier = 5
            elif matched:
                tier = 4
            else:
                tier = 1
        elif cat == 2:
            if len(matched) == 2:
                tier = 4
            elif pocket:
                tier = 3 if hr[0] > btop else 2 if hr[0] > second else 1
            elif matched:
                tier = pair_tier(matched[0], [r for r in hr if r != matched[0]][0])
            else:
                tier = 1 if hr[0] >= 10 else 0
        elif cat == 1:
            if pocket:
                tier = 3 if hr[0] > btop else 2 if hr[0] > second else 1
            elif matched:
                tier = pair_tier(matched[0], [r for r in hr if r != matched[0]][0])
            else:
                tier = 1 if hr[0] == 12 else 0
        else:
            tier = 1 if hr[1] > btop else 0
        overs = (not pocket) and hr[1] > btop and cat == 0
        outs, fd, nut_fd, sdr = self._draws(cards, board)
        if game.street == 1 and tier <= 1 and overs:
            outs += 2
        missed = False
        if game.street == 3 and tier <= 1:
            o4, _, _, _ = self._draws(cards, board[:4])
            missed = o4 >= 8
        # texture
        sc = Counter(bs)
        maxs = max(sc.values())
        conn = 0
        for i in range(len(bsorted)):
            for j in range(i + 1, len(bsorted)):
                if bsorted[i] - bsorted[j] <= 4:
                    conn += 1
        wetness = (0.45 if maxs == 2 else 0.85 if maxs >= 3 else 0.0) + 0.2 * min(conn, 3) - (0.15 if paired_board else 0)
        wet = wetness >= 0.5
        dry_high = (not wet) and btop >= 11
        scare = game.street >= 2 and board[-1] >> 2 >= 11 and (board[-1] >> 2) > max(br[:-1])
        # position / aggressor / opponents
        n = game.n
        order = lambda i: (i - game.button - 1) % n  # noqa: E731
        live = [s for s in game.seats if not s.folded and not s.allin and s is not seat]
        ip = all(order(seat.idx) > order(o.idx) for o in live)
        if game.street == 1:
            aggressor = game.pf_aggressor == seat.idx
        else:
            aggressor = game.last_aggressor == seat.idx
        aggressor = aggressor and game.n_raises_street == 0
        n_opp = len([s for s in game.seats if not s.folded and s is not seat])
        pot = game.pot_total()
        return dict(tier=tier, cat=cat, outs=outs, fd=fd, nut_fd=nut_fd, overs=overs, missed=missed, wet=wet,
                    wetness=wetness, dry_high=dry_high, scare=scare, ip=ip, aggressor=aggressor, n_opp=n_opp,
                    multi=n_opp >= 2, spr=seat.stack / max(1, pot), paired=paired_board)

    # --------------------------------------------------------- postflop
    def _postflop(self, game, seat):
        f = self._features(game, seat)
        adj = self._adjust(game, seat)
        tc = game.to_call(seat)
        if tc == 0:
            return self._no_bet(game, seat, f, adj)
        return self._facing_bet(game, seat, f, adj, tc)

    def _no_bet(self, game, seat, f, adj):
        p = self.p
        st = game.street
        tier = f["tier"]
        rr = self.rng.random()
        multi = f["multi"]
        strong_draw = f["outs"] >= 8
        weak_draw = 4 <= f["outs"] < 8
        if tier >= 4:
            slow = p["slowplay"] * (1.5 if (not f["wet"] and st == 1) else 0.6) * (0.5 if multi else 1.0)
            if st < 3 and rr < slow:
                return "check", 0
            frac = 0.75 if (f["wet"] or st == 3) else 0.6
            if st == 3 and tier == 5:
                frac = 0.9
            return "raise", self._bet(game, seat, frac)
        if tier == 3:
            if st == 3:
                freq = 0.3 + 0.6 * p["thin"] * adj["thin"]
                if multi:
                    freq -= 0.15
            else:
                freq = {1: 0.85, 2: 0.7}[st]
                if not f["ip"]:
                    freq -= 0.1
                if multi:
                    freq -= 0.1
                if f["wet"]:
                    freq += 0.1
                freq *= 0.8 + 0.5 * p["thin"]
            if rr < freq:
                return "raise", self._bet(game, seat, 0.7 if f["wet"] else 0.55)
            return "check", 0
        if tier == 2:
            if st == 1 and f["aggressor"] and rr < p["cbet"] * (0.8 if f["wet"] else 1.0) * (0.6 if multi else 1.0):
                return "raise", self._bet(game, seat, 0.6 if f["wet"] else 0.4)
            freq = {1: 0.25, 2: 0.2, 3: 0.15}[st] * (p["thin"] / 0.4)
            if f["ip"] and st == 1:
                freq += 0.15
            if st == 3:
                freq *= adj["thin"]
            if rr < min(0.7, freq):
                return "raise", self._bet(game, seat, 0.45)
            return "check", 0
        if strong_draw and st < 3:
            freq = p["semibluff"] * (0.8 if multi else 1.0) * (1.1 if f["ip"] else 0.9) * adj["bluff"]
            if rr < freq:
                return "raise", self._bet(game, seat, 0.65)
            return "check", 0
        if st == 1 and f["aggressor"]:
            base = p["cbet"] * (0.65 if f["wet"] else 1.0) * adj["bluff"]
            base *= 0.85 if f["n_opp"] == 2 else 0.6 if f["n_opp"] >= 3 else 1.0
            if f["dry_high"]:
                base *= 1.15
            if weak_draw or f["overs"]:
                base *= 1.15
            if rr < base:
                return "raise", self._bet(game, seat, 0.6 if f["wet"] else 0.33)
            return "check", 0
        if st == 2 and f["aggressor"]:
            base = p["barrel"] * (1.0 if (weak_draw or f["overs"]) else 0.6) * (1.25 if f["scare"] else 1.0)
            base *= adj["bluff"] * (0.6 if multi else 1.0)
            if rr < base:
                return "raise", self._bet(game, seat, 0.65)
            return "check", 0
        if st == 3:
            base = p["river_bluff"] * adj["bluff"] * (0.5 if multi else 1.0) * (1.3 if f["missed"] else 0.6)
            base *= 1.2 if f["aggressor"] else 0.8
            if rr < base:
                return "raise", self._bet(game, seat, 0.7)
            return "check", 0
        if f["ip"]:  # checked to us: stab
            base = p["stab"] * adj["bluff"] * (0.6 if multi else 1.0) * (1.2 if (weak_draw or f["overs"]) else 0.8)
            if rr < base:
                return "raise", self._bet(game, seat, 0.5)
            return "check", 0
        if rr < p["donk"] * (1.3 if weak_draw else 1.0):
            return "raise", self._bet(game, seat, 0.5)
        return "check", 0

    def _facing_bet(self, game, seat, f, adj, tc):
        p = self.p
        st = game.street
        tier = f["tier"]
        pot = game.pot_total()
        bet_frac = tc / max(1, pot - tc)
        pot_odds = tc / (pot + tc)
        n_r = game.n_raises_street
        big = bet_frac > 0.8
        huge = bet_frac > 1.3
        allin_call = tc >= seat.stack
        pressure = p["fold_pressure"]
        station = p["station"]
        multi = f["multi"]
        rr = self.rng.random()
        r2 = self.rng.random()

        def call_or_fold(freq):
            freq = freq * adj["call"] / pressure + station * 0.5
            return ("call", 0) if rr < min(0.97, freq) else ("fold", 0)

        if tier >= 4:
            if st == 1 and not f["wet"] and rr < p["slowplay"]:
                return "call", 0
            if n_r >= 2 and tier == 4 and st == 3:
                return "call", 0  # non-nut vs river re-raise: call, don't war
            raise_freq = (0.7 if st < 3 else 0.6) * adj["call"]
            if r2 < raise_freq:
                return "raise", self._raise(game, seat)
            return "call", 0
        if tier == 3:
            if n_r >= 2:
                freq = (0.5 if st < 3 else 0.35) * (0.5 if huge else 1.0)
                return call_or_fold(freq)
            raise_f = ((0.25 if f["wet"] else 0.12) * (p["checkraise"] / 0.25)) if st == 1 else 0.08
            if st < 3 and r2 < raise_f:
                return "raise", self._raise(game, seat)
            freq = {1: 0.9, 2: 0.8, 3: 0.65}[st]
            if big:
                freq -= 0.15
            if huge:
                freq -= 0.25
            if multi:
                freq -= 0.1
            return call_or_fold(freq)
        if tier == 2:
            if n_r >= 2:
                return call_or_fold(0.15 if not huge else 0.05)
            if st < 3 and r2 < p["bluff"] * 0.15 * adj["bluff"]:
                return "raise", self._raise(game, seat)
            freq = {1: 0.75, 2: 0.5, 3: 0.35}[st]
            if big:
                freq -= 0.2
            if huge:
                freq -= 0.3
            if multi:
                freq -= 0.15
            if allin_call and st < 3:
                freq -= 0.2
            return call_or_fold(freq)
        if f["outs"] >= 4 and st < 3:
            per_card = 0.04 if (allin_call and st == 1) else 0.02
            eq = f["outs"] * per_card + 0.03 + (0.04 if f["ip"] else 0.0)
            if f["outs"] >= 8 and st == 1 and n_r == 1 and r2 < p["semibluff"] * 0.35 * adj["bluff"]:
                return "raise", self._raise(game, seat)
            if eq * adj["call"] + station * 0.15 >= pot_odds:
                return "call", 0
            if bet_frac < 0.5 and rr < p["float"] * 0.5:
                return "call", 0
            return "fold", 0
        if tier == 1:
            if n_r >= 2:
                return call_or_fold(0.03)
            if st == 1 and f["ip"] and r2 < p["bluff"] * 0.25 * adj["bluff"]:
                return "raise", self._raise(game, seat)
            freq = {1: 0.35, 2: 0.15, 3: 0.1}[st]
            if big:
                freq *= 0.4
            if st == 1 and f["ip"] and bet_frac < 0.6:
                freq += p["float"] * 0.6
            if allin_call:
                freq *= 0.3
            return call_or_fold(freq)
        # air
        if n_r >= 2 or allin_call:
            return "fold", 0
        if st < 3 and n_r == 1 and r2 < p["bluff"] * 0.2 * adj["bluff"]:
            return "raise", self._raise(game, seat)
        if st == 1 and f["ip"] and bet_frac < 0.6 and rr < p["float"] * 0.4:
            return "call", 0
        if bet_frac < 0.5 and rr < station * 0.3:
            return "call", 0
        return "fold", 0

    def decide(self, game, seat):
        if game.street == 0:
            return self._preflop(game, seat)
        return self._postflop(game, seat)


class SimpleHeroBot(Bot):
    """Used only by headless tests to stand in for the human."""
    pass
