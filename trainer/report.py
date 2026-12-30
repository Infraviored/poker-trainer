"""One compact German text over all stored hands, to paste into a chat with an AI coach."""
from collections import Counter, defaultdict

from .analysis import aggregate, tag_de
from .bots import STYLES, STYLE_INFO
from .cards import describe, hand_class, num, pretty
from .walk import real_winners

LIMIT = 25000
WORD = {"ok": "Gut", "note": "Okay", "minor": "Geht besser", "major": "Fehler", "close": "Knapp, beides in Ordnung"}
STREET = {"preflop": "Vor Flop", "flop": "Flop", "turn": "Turn", "river": "River"}
ENDINGS = ("vor dem Flop gepasst", "nach dem Flop gepasst", "ohne Aufdecken bis zum Ende", "bis zum Aufdecken")
STATS = [("vpip", "Hände gespielt %", None), ("pfr", "vor dem Flop erhöht %", None),
         ("three_bet", "nachgesteigert %", "three_bet_opp"), ("fold_to_3bet", "nach Nachsteigern gepasst %", "faced_3bet"),
         ("ats", "Blinds angegriffen %", "ats_opp"), ("cbet", "Flop weitergesetzt %", "cbet_opp"),
         ("fold_to_cbet", "gegen Weitersetzen gepasst %", "fcb_opp"), ("af", "Angriffslust (setzen+erhöhen je Mitgehen)", None),
         ("wtsd", "bis zum Aufdecken %", "saw_flop"), ("wsd", "beim Aufdecken gewonnen %", None),
         ("wwsf", "nach gesehenem Flop gewonnen %", "saw_flop")]
QUESTION = (
    "Du bist mein Poker-Coach (Texas Hold'em, No Limit). Unten sind meine Daten aus einem Übungs-Trainer gegen Computergegner. "
    "Der Trainer bewertet die meisten meiner Züge als gut, trotzdem verliere ich viel. "
    "Finde meine häufigsten und meine teuersten Fehler, auch solche, die der Trainer nicht erkennt. "
    "Gib mir genau 3 konkrete Regeln, die ich am Tisch anwenden kann. Antworte in einfachem Deutsch und erkläre Fachwörter. "
    "Die Bewertungen sind Faustregeln (Starthand-Tabelle vor dem Flop, geschätzte Gewinnchance danach), keine exakte Lösung: Prüfe sie kritisch. "
    "'Knapp, beides in Ordnung' ist kein Fehler. Die Gewinnchance ist aus dem Spielverhalten der Computergegner geschätzt und gilt nicht für echte Menschen. "
    "Und ein paar hundert Hände schwanken stark: Ein Minus allein beweist noch keinen Fehler.")


def _sign(x):
    return ("+" if x > 0 else "") + num(x)


def _cards(cs):
    return " ".join(pretty(c) for c in cs)


def _who(seat):
    if seat["is_hero"]:
        return "DU"
    label = STYLES[seat["bot"]]["label"] if seat.get("bot") in STYLES else seat["name"]
    return f"{label}({seat['position']})"


def _net(rec):
    return next(s for s in rec["seats"] if s["is_hero"])["net"] / rec["bb"]


def _ending(rec):
    hero = next(s for s in rec["seats"] if s["is_hero"])
    fold = next((a["street"] for a in rec["actions"] if a["seat"] == hero["idx"] and a["type"] == "fold"), None)
    if fold:
        return ENDINGS[0] if fold == "preflop" else ENDINGS[1]
    return ENDINGS[3] if rec["showdown"] else ENDINGS[2]


def _allin(rec):
    hero = next(s for s in rec["seats"] if s["is_hero"])
    return hero["invested"] >= hero["start_stack"] > 0


def _group(cls):
    ranks = "23456789TJQKA"
    hi, lo = ranks.index(cls[0]), ranks.index(cls[1])
    if hi == lo:
        return "hohe Paare (10 bis Ass)" if lo >= 8 else "kleine und mittlere Paare"
    if lo >= 8:
        return "zwei hohe Karten (10 bis Ass)"
    if hi == 12:
        return "Ass mit kleiner Karte"
    if cls.endswith("s"):
        return "gleichfarbige Nachbarn" if hi - lo == 1 else "sonstige gleichfarbige"
    return "sonstige"


def _grade_of(rv):
    seen = {d["verdict"] for d in rv.get("decisions", [])}
    if not seen:
        return "ohne eigenen Zug"
    if seen & {"major", "minor"}:
        return "mit mindestens einem Fehler oder 'Geht besser'"
    return "nur 'Gut'" if seen == {"ok"} else "auch 'Okay' oder 'Knapp', kein Fehler"


def _line(label, nets):
    nets = list(nets)
    lost = sum(x for x in nets if x < 0)
    return f"- {label}: {len(nets)} Hände, {_sign(sum(nets))} bb (davon Verluste {num(lost)} bb)"


def _verdict(d):
    text = WORD[d["verdict"]]
    s = d.get("simple") or {}
    if d["verdict"] in ("major", "minor") and s.get("best"):
        text += f", besser {s['best']}"
    if s.get("chance") and d["street"] != "preflop":
        need = dict(s.get("facts") or []).get("Nötig zum Mitgehen")
        text += f", Chance {s['chance']}" + (f", nötig {need}" if need else "")
    return f"[{text}]"


def hand_text(hid, rec, rv):
    bb = rec["bb"]
    seats = rec["seats"]
    hero = next(s for s in seats if s["is_hero"])
    stack = num(hero["start_stack"] / bb)
    out = [f"#{hid}: du {hero['position']} {_cards(hero['cards'])}, Stapel {stack} bb, Ergebnis {_sign(hero['net'] / bb)} bb"
           + (" (All-in)" if _allin(rec) else "")]
    decisions = iter(rv.get("decisions", []))
    board = rec["board"]
    for street, n in (("preflop", 0), ("flop", 3), ("turn", 4), ("river", 5)):
        if n > len(board):
            break
        parts = []
        for a in rec["actions"]:
            if a["street"] != street or a["forced"]:
                continue
            seat = seats[a["seat"]]
            kind = a["type"]
            if kind == "fold" and street == "preflop" and not seat["is_hero"]:
                continue
            text = {"fold": "passt", "check": "checkt", "call": f"geht mit {num(a['amount'] / bb)}",
                    "bet": f"setzt {num((a['to'] or 0) / bb)}"}.get(kind) or f"erhöht auf {num((a['to'] or 0) / bb)}"
            if seat["is_hero"]:
                d = next(decisions, None)
                if d:
                    text += " " + _verdict(d)
            parts.append(f"{_who(seat)} {text}")
        head = STREET[street] + (f" {_cards(board[:n] if n == 3 else board[n - 1:n])}" if n else "")
        out.append(f"  {head}: " + (", ".join(parts) or "niemand setzt (All-in)"))
    shown = [f"{_who(s)} {_cards(s['cards'])}" + (f" ({describe(s['hand_value'])})" if s.get("hand_value") is not None else "")
             for s in seats if not s["folded"] and not s["is_hero"]]
    winners = " und ".join(_who(seats[i]) for i in real_winners(rec))
    mine = f"du {describe(hero['hand_value'])}; " if hero.get("hand_value") is not None else ""
    out.append(f"  Ende: {mine}{'Gegner hatte ' + ', '.join(shown) if shown else 'kein Gegner mehr dabei'}. Gewinner: {winners}.")
    return "\n".join(out)


def build(records):
    """records: list of (id, rec, review), reviews graded with the current rules."""
    if not records:
        return QUESTION + "\n\nNoch keine Hände gespeichert."
    stats = aggregate((rec, rv) for _, rec, rv in records)
    nets = {hid: _net(rec) for hid, rec, _ in records}
    total = sum(nets.values())
    n = len(records)
    stacks = Counter(round(next(s for s in rec["seats"] if s["is_hero"])["start_stack"] / rec["bb"]) for _, rec, _ in records)
    usual, usual_n = stacks.most_common(1)[0]
    out = [QUESTION, "", "Alle Beträge in Big Blinds (bb). Positionen: UTG früh, BTN Geber (beste), SB/BB Blinds.",
           f"Tisch meist mit {stats['table_size']} Spielern. {usual_n} von {n} Händen begannen mit {usual} bb Stapel"
           + (" (im Übungsmodus beginnt jede Hand neu)." if usual_n > n * 0.9 else "."),
           "", "## Gesamt", f"{n} Hände, Ergebnis {_sign(total)} bb, {_sign(total / n * 100)} bb je 100 Hände."]
    by = defaultdict(list)
    for hid, rec, _ in records:
        by[_ending(rec)].append(nets[hid])
    out += [_line(k, by[k]) for k in ENDINGS if by[k]]
    allin = [nets[h] for h, rec, _ in records if _allin(rec)]
    out.append(_line(f"All-in-Hände (in den Zeilen oben enthalten; {sum(x > 0 for x in allin)} gewonnen)", allin))
    out.append("\n## Nach Sitzplatz (Hände, bb)")
    out.append(", ".join(f"{p} {v['hands']}: {_sign(v['net_bb'])}" for p, v in stats["positions"].items()))
    groups = defaultdict(list)
    for hid, rec, _ in records:
        hero = next(s for s in rec["seats"] if s["is_hero"])
        groups[_group(hand_class(*hero["cards"]))].append((nets[hid], _ending(rec) != ENDINGS[0]))
    out.append("\n## Nach Starthand (Hände, davon weitergespielt, bb)")
    out += [f"- {k}: {len(v)}, {sum(p for _, p in v)}, {_sign(sum(x for x, _ in v))}" for k, v in sorted(groups.items(), key=lambda t: sum(x for x, _ in t[1]))]

    verdicts, mistakes, good = Counter(), defaultdict(set), defaultdict(list)
    counts = Counter()
    for hid, _, rv in records:
        for d in rv.get("decisions", []):
            verdicts[d["verdict"]] += 1
            if d["verdict"] in ("major", "minor"):
                key = (tag_de((d.get("simple") or {}).get("tag")), d["street"], d["verdict"])
                counts[key] += 1
                mistakes[key].add(hid)
            elif d["verdict"] == "ok":
                good[(d["street"], d["chosen"])].append(hid)
    out.append("\n## Bewertungen meiner Züge (neu nach den heutigen Regeln)")
    out.append(", ".join(f"{WORD[k]} {verdicts[k]}" for k in WORD))
    out.append("Fehler nach Art (Phase, Stufe): Anzahl, Summe der Ergebnisse der betroffenen Hände. Eine Hand kann in mehreren Zeilen stehen.")
    for key, c in sorted(counts.items(), key=lambda t: sum(nets[h] for h in mistakes[t[0]])):
        out.append(f"- {key[0]} ({STREET[key[1]]}, {WORD[key[2]]}): {c} Mal, {_sign(sum(nets[h] for h in mistakes[key]))} bb")
    if not counts:
        out.append("- keine")
    act = {"fold": "Passen", "check": "Checken", "call": "Mitgehen", "raise": "Setzen/Erhöhen"}
    out.append("Als 'Gut' bewertete Züge: Anzahl, Summe der Ergebnisse der Hände, in denen sie vorkamen.")
    for (street, chosen), ids in sorted(good.items(), key=lambda t: sum(nets[h] for h in set(t[1]))):
        out.append(f"- {STREET[street]} {act[chosen]}: {len(ids)} Mal, {_sign(sum(nets[h] for h in set(ids)))} bb")

    losers = sorted((h for h in nets if nets[h] < 0), key=lambda h: nets[h])
    lost = -sum(nets[h] for h in losers)
    top = losers[:12]
    out.append("\n## Wo das Geld bleibt")
    if losers:
        part = -sum(nets[h] for h in top)
        out.append(f"Alle Verlusthände zusammen: {len(losers)} Hände, -{num(lost)} bb. Die {len(top)} größten davon: -{num(part)} bb "
                   f"({num(100 * part / lost, 0)} % aller Verluste). Ohne diese {len(top)} Hände wäre das Ergebnis {_sign(total + part)} bb.")
    by = defaultdict(list)
    for hid, _, rv in records:
        by[_grade_of(rv)].append(nets[hid])
    out += [_line("Hände " + k, v) for k, v in sorted(by.items(), key=lambda t: sum(t[1]))]
    out.append("Verluste in Händen mit nur 'Gut' können Pech sein oder ein blinder Fleck der Bewertung; aus der Bewertung allein lässt sich das nicht unterscheiden.")

    out.append("\n## Kennzahlen (Ziel; n = Gelegenheiten)")
    targets = stats["targets"]
    for key, label, chances in STATS:
        value = stats.get(key)
        if value is None:
            continue
        lo_hi = targets.get(key)
        extra = [f"Ziel {num(lo_hi[0])}–{num(lo_hi[1])}"] if lo_hi else []
        if chances:
            extra.append(f"n={stats[chances]}")
        out.append(f"- {label}: {num(value)}" + (f" ({', '.join(extra)})" if extra else ""))

    styles = Counter(s["bot"] for _, rec, _ in records for s in rec["seats"] if not s["is_hero"] and not s.get("out") and s.get("bot") in STYLES)
    out.append("\n## Gegnertypen")
    out += [f"- {STYLES[k]['label']}: {STYLE_INFO[k]['desc']} Gegen ihn: {STYLE_INFO[k]['exploit']}" for k, _ in styles.most_common()]

    every = {hid: (rec, rv) for hid, rec, rv in records}
    head = "\n".join(out)
    big = [hand_text(h, *every[h]) for h in top]
    # further mistake hands, one per kind in turn, the costliest first
    queues = [sorted(mistakes[k] - set(top), key=lambda h: nets[h]) for k, _ in counts.most_common()]
    extra = []
    while len(extra) < 8 and any(queues):
        for q in queues:
            while q and q[0] in extra:
                q.pop(0)
            if q and len(extra) < 8:
                extra.append(q.pop(0))
    text = head + f"\n\n## Die {len(big)} größten Verlusthände\n" + "\n".join(big)
    more = []
    for h in extra:
        block = hand_text(h, *every[h])
        if len(text) + sum(map(len, more)) + len(block) > LIMIT - 200:
            break
        more.append(block)
    if more:
        text += "\n\n## Weitere typische Fehlerhände\n" + "\n".join(more)
    return text
