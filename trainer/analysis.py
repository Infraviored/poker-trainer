"""Hand review (per decision) and aggregate hero statistics / leak finder."""
import hashlib
import random
from collections import Counter, defaultdict
from math import comb
from . import basics, coach as live, rangemodel, ranges
from .bots import HAND_RANK
from .walk import result_reason
from .cards import equity, equity_vs_random, hand_class, card_str, describe, eval7, num, pretty

_rng = random.Random(12345)
def _stamp(*files):
    h = hashlib.sha256()
    for name in files:
        with open(name, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:10]


RULES = _stamp(live.__file__, basics.__file__, ranges.__file__, rangemodel.__file__, rangemodel.TABLE_FILE)  # stored verdicts carrying another stamp were graded by other rules
_PF_EQ = {}  # 169-class -> preflop equity vs one random hand (cached)


def _pf_equity(cards):
    cls = hand_class(*cards)
    if cls not in _PF_EQ:
        _PF_EQ[cls] = equity_vs_random(list(cards), [], 1, n=600, rng=random.Random(hash(cls) & 0xFFFF))
    return _PF_EQ[cls]


def _p(x):
    return f"{100 * x:.0f}%" if abs(100 * x - round(100 * x)) < 0.05 or x * 100 >= 10 else f"{100 * x:.1f}%"


def _pb(c, bb):
    return f"{c / bb:.1f}"


def _cards(cs):
    return " ".join(pretty(c) for c in cs)


def _bb(chips, bb):
    return round(chips / bb, 2)


def _preflop_situation(rec, d, hero):
    seats = {s["idx"]: s["position"] for s in rec["seats"]}
    return ranges.classify_preflop(rec["actions"][: d["n_action"]], hero["idx"], lambda i: seats[i])


def _grade(rec, d, hero, hand):
    """The verdict on one decision, and before the flop the spot it was judged in."""
    bb, chosen = rec["bb"], d["chosen"]
    styles = {s["idx"]: s.get("bot") for s in rec["seats"]}
    if d["street"] != "preflop":
        simple = live.postflop(hero["cards"], d, chosen, rec["actions"], bb, styles)
        simple["rules"] = basics.postflop(hero["cards"], d, hero["position"], rec["n_players"], simple, rec["actions"], bb, styles)
        return simple, None
    sit, opener_pos, n_limp = _preflop_situation(rec, d, hero)
    rec_act, label = ranges.recommend(hand, ranges.chart_position(hero["position"], rec["n_players"]), sit, opener_pos, n_limp)
    simple = live.preflop(hand, d, chosen, rec_act, sit, n_limp, bb, actions=rec["actions"],
                          positions={s["idx"]: s["position"] for s in rec["seats"]},
                          hero_pos=hero["position"], opener_pos=opener_pos, styles=styles, n_players=rec["n_players"])
    simple["rules"] = basics.preflop(hand, hero["position"], rec["n_players"], sit, opener_pos, n_limp, rec_act)
    return simple, (sit, opener_pos, n_limp, rec_act, label)


def _totals(decisions):
    """Counts and tags over the graded decisions of one hand."""
    majors = sum(d["verdict"] == "major" for d in decisions)
    return {
        "n_mistakes": majors, "n_minor": sum(d["verdict"] == "minor" for d in decisions),
        "summary": "Keine groben Fehler" if majors == 0 else f"{majors} grobe{'r' if majors == 1 else ''} Fehler",
        "tags": [d["simple"]["tag"] or "Fehler" for d in decisions if d["verdict"] == "major"],
    }


def regrade(rec, review):
    """A stored review brought to the current rules. Only the verdicts are computed again, not the
    Monte-Carlo background numbers, which do not depend on the rules."""
    hero = next(s for s in rec["seats"] if s["is_hero"])
    todo = [d for d in rec["hero_decisions"] if d["chosen"] is not None]
    old = review.get("decisions")
    if old is None or len(old) != len(todo):
        return review_hand(rec)
    hand = hand_class(*hero["cards"])
    for out, d in zip(old, todo):
        simple, _ = _grade(rec, d, hero, hand)
        out.update(simple=simple, verdict=simple["verdict"], text=simple["why"])
    return {**review, **_totals(old), "rules": RULES}


def review_hand(rec):
    hero = next(s for s in rec["seats"] if s["is_hero"])
    bb = rec["bb"]
    hand = hand_class(*hero["cards"])
    decisions = []
    for d in rec["hero_decisions"]:
        if d["chosen"] is None:
            continue
        chosen = d["chosen"]
        pot = d["pot"]
        tc = d["to_call"]
        out = {
            "street": d["street"], "board": " ".join(card_str(c) for c in d["board"]),
            "pot_bb": _bb(pot, bb), "to_call_bb": _bb(tc, bb), "chosen": chosen,
            "to_bb": _bb(d["to"], bb) if d.get("to") else None, "n_in_hand": d["n_in_hand"],
            # what the mistake was about, to find the most expensive one
            "cost_bb": _bb(min(d["to"] - d["street_invested"], tc + max((v["stack"] for v in d["villains"]), default=0))
                           if chosen == "raise" and d.get("to") else tc if chosen == "call" else pot / 2, bb),
        }
        pot_odds = tc / (pot + tc) if tc > 0 else None
        out["pot_odds"] = round(pot_odds, 3) if pot_odds is not None else None
        simple, spot = _grade(rec, d, hero, hand)
        if spot:
            sit, opener_pos, n_limp, rec_act, label = spot
            out.update({"situation": sit, "recommended": rec_act, "chart": label})
            out["math"] = _math_preflop(d, hero, hand, sit, opener_pos, n_limp, rec_act, label, bb, rec["n_players"])
        else:
            vill = [v["cards"] for v in d["villains"]]
            eq_known = equity(hero["cards"], vill, d["board"], n=400, rng=_rng)
            eq_rand = equity_vs_random(hero["cards"], d["board"], n_opp=min(len(vill), 2), n=300, rng=_rng)
            made = describe(eval7(hero["cards"] + d["board"]))
            out.update({"eq_known": round(eq_known, 3), "eq_random": round(eq_rand, 3), "made": made})
            out["math"] = _math_postflop(d, hero, eq_known, eq_rand, pot_odds, bb)
        out.update(simple=simple, verdict=simple["verdict"], text=simple["why"])
        decisions.append(out)
    return {
        "hand": hand, "position": hero["position"], "net_bb": _bb(hero["net"], bb),
        "decisions": decisions, **_totals(decisions), "result": result_reason(rec), "rules": RULES,
    }


# ------------------------------------------------------------ math explain
def _range_line(name, r):
    if not r:
        return None
    return f"{name} ({r.pct():.1f}% of hands): {r.text}"


def _math_preflop(d, hero, hand, sit, opener_pos, n_limp, rec_act, label, bb, n_players):
    """Human-readable calculation steps for a preflop decision."""
    L = []
    pot, tc, to = d["pot"], d["to_call"], d.get("to")
    chosen = d["chosen"]
    rank = HAND_RANK.get(hand, 168) + 1
    pf_eq = _pf_equity(hero["cards"])
    pct = 100 * rank / 169
    tier = f"top {pct:.0f}%" if pct <= 50 else f"bottom {100 - pct:.0f}%"
    L.append(f"Hand {hand} ({_cards(hero['cards'])}): strength rank {rank} of 169 ({tier} of starting hands), "
             f"{_p(pf_eq)} equity vs one random hand")
    r_set, c_set, default, _ = ranges.situation_ranges(ranges.chart_position(hero["position"], n_players), sit, opener_pos, n_limp)
    if sit in ("rfi", "limped"):
        where = "folded to you" if sit == "rfi" else f"{n_limp} limper{'s' if n_limp > 1 else ''} in front"
        L.append(f"Spot: {hero['position']}, {where} → chart “{label}”")
    elif sit == "vs_open":
        L.append(f"Spot: {hero['position']} facing an open from {opener_pos} → chart “{label}”")
    else:
        L.append(f"Spot: {hero['position']} facing a {'3-bet' if sit == 'vs_3bet' else '4-bet or more'} → chart “{label}”")
    rname = {"rfi": "Open range", "limped": "Iso-raise range", "vs_open": "3-bet range", "vs_3bet": "4-bet range"}.get(sit, "Raise range")
    for name, r in ((rname, r_set), ("Call range", c_set)):
        line = _range_line(name, r)
        if line:
            L.append(line + (f" → {hand} IN" if hand in r else f" → {hand} not in"))
    if not r_set and not c_set:
        L.append("No raise needed: nobody raised, you can see the flop for free")
    L.append(f"Chart answer: {rec_act.upper()}" + (f" (you chose {chosen})" if chosen != rec_act else " (matches)"))
    if tc > 0:
        L.append(f"Pot odds: call {_pb(tc, bb)} to win {_pb(pot, bb)} → {_pb(tc, bb)} / ({_pb(pot, bb)} + {_pb(tc, bb)}) "
                 f"= {_p(tc / (pot + tc))} equity needed")
        agg = next((v for v in d["villains"] if v["seat"] == d.get("last_aggressor")), None)
        if agg:
            eq_v = equity(hero["cards"], [agg["cards"]], [], n=400, rng=_rng)
            ev = eq_v * (pot + tc) - tc
            L.append(f"Equity vs raiser's actual {_cards(agg['cards'])} ({hand_class(*agg['cards'])}): {_p(eq_v)} "
                     f"(hindsight; vs random {_p(pf_eq)})")
            L.append(f"EV(call) = {_p(eq_v)} × ({_pb(pot, bb)} + {_pb(tc, bb)}) − {_pb(tc, bb)} = {ev / bb:+.2f} bb "
                     f"(immediate odds only; ignores postflop play)")
            if agg.get("stack") is not None:
                eff = min(d["stack"], agg["stack"])
                depth = ("short: shove-or-fold territory, little implied odds" if eff < 25 * bb else
                         "deep: implied odds matter, speculative hands gain value" if eff > 150 * bb else
                         "standard depth, charts assume ~100 bb")
                L.append(f"Effective stack = min(you {_pb(d['stack'], bb)}, raiser {_pb(agg['stack'], bb)}) = "
                         f"{_pb(eff, bb)} bb behind → {depth}")
    if chosen == "raise" and to:
        risk = to - d["street_invested"]
        if tc > 0:
            L.append(f"Your raise to {_pb(to, bb)} risks {_pb(risk, bb)} to win {_pb(pot, bb)} → as a pure bluff it needs "
                     f"folds ≥ {_pb(risk, bb)} / ({_pb(risk, bb)} + {_pb(pot, bb)}) = {_p(risk / (risk + pot))}")
            if d["current_bet"]:
                L.append(f"Sizing: {to / d['current_bet']:.1f}× the raise you faced (standard 3× in position, 3.5–4× out of position)")
        else:
            L.append(f"Open to {_pb(to, bb)}: steals {_pb(pot, bb)} when everyone folds → breakeven fold rate "
                     f"{_pb(to, bb)} / ({_pb(to, bb)} + {_pb(pot, bb)}) = {_p(to / (to + pot))}; standard open 2–3 bb")
    return L


def _outs(hero, villains, board):
    """(hero_ahead, outs_for_hero_or_villain, remaining_cards). Outs = next cards that
    flip who is ahead (hero behind → cards that put hero in front; hero ahead → villain outs)."""
    known = set(hero) | set(board)
    for v in villains:
        known.update(v)
    rem = [c for c in range(52) if c not in known]
    hv = eval7(list(hero) + list(board))
    vv = max(eval7(list(v) + list(board)) for v in villains)
    ahead = hv > vv
    outs = []
    for c in rem:
        b = list(board) + [c]
        h2 = eval7(list(hero) + b)
        v2 = max(eval7(list(v) + b) for v in villains)
        if (ahead and v2 > h2) or (not ahead and h2 > v2):
            outs.append(c)
    return ahead, hv == vv, outs, len(rem)


def _math_postflop(d, hero, eq_known, eq_rand, pot_odds, bb):
    L = []
    pot, tc, to = d["pot"], d["to_call"], d.get("to")
    chosen = d["chosen"]
    street = d["street"]
    board = d["board"]
    vill = [v["cards"] for v in d["villains"]]
    n_v = len(vill)
    made = describe(eval7(hero["cards"] + board))
    L.append(f"You: {_cards(hero['cards'])} on {_cards(board)} → {made}")
    L.append("Opponent" + ("s" if n_v > 1 else "") + " actually held: " +
             ", ".join(f"{_cards(v['cards'])} ({describe(eval7(v['cards'] + board))})" for v in d["villains"]))
    how = "exact enumeration of every runout" if street in ("turn", "river") else "400-sample Monte Carlo"
    L.append(f"Equity vs those exact hands: {_p(eq_known)} ({how}) · vs {min(n_v, 2)} random hand"
             f"{'s' if min(n_v, 2) > 1 else ''}: {_p(eq_rand)} (what you could estimate at the table)")
    if street != "river":
        ahead, tied, outs, n_rem = _outs(hero["cards"], vill, board)
        cards_left = 2 if street == "flop" else 1
        if tied:
            L.append("Currently tied with the best opponent hand")
        elif outs or not ahead:
            n = len(outs)
            if cards_left == 2:
                exact = 1 - comb(n_rem - n, 2) / comb(n_rem, 2)
                rule = f"rule of 4: {n} × 4 ≈ {_p(min(1, n * 0.04))}"
            else:
                exact = n / n_rem
                rule = f"rule of 2: {n} × 2 ≈ {_p(n * 0.02)}"
            who = "You are behind. Your outs" if not ahead else "You are ahead. Opponent outs"
            lst = _cards(outs) if n <= 14 else f"{n} cards"
            L.append(f"{who} ({n} of {n_rem} unseen cards): {lst} → {rule} (exact {_p(exact)} to hit by {'river' if cards_left == 2 else 'next card'})")
        else:
            L.append("You are ahead and the opponent is drawing dead on the next card")
    stacks = [v.get("stack") for v in d["villains"] if v.get("stack") is not None and not v.get("allin")]
    if stacks and pot > 0 and d["stack"] > 0:
        eff = min(d["stack"], max(stacks))
        spr = eff / pot
        hint = ("low SPR: committed with top pair or better" if spr < 3 else
                "high SPR: only stack off with two pair+ or strong draws" if spr > 8 else
                "medium SPR: top pair good kicker is usually a value hand")
        L.append(f"SPR = effective stack / pot = {_pb(eff, bb)} / {_pb(pot, bb)} = {spr:.1f} → {hint}")
    if tc > 0:
        before = pot - tc
        if before > 0:
            L.append(f"Facing {_pb(tc, bb)} into {_pb(before, bb)} ({_p(tc / before)} of pot)")
        L.append(f"Pot odds = call / (pot + call) = {_pb(tc, bb)} / ({_pb(pot, bb)} + {_pb(tc, bb)}) = {_p(pot_odds)} equity needed")
        ev = eq_known * (pot + tc) - tc
        L.append(f"EV(call) = equity × (pot + call) − call = {_p(eq_known)} × {_pb(pot + tc, bb)} − {_pb(tc, bb)} = {ev / bb:+.2f} bb "
                 f"→ {'profitable' if ev > 0 else 'losing'} call vs their actual hand")
        ev_r = eq_rand * (pot + tc) - tc
        L.append(f"Same with table-estimate equity {_p(eq_rand)}: EV = {ev_r / bb:+.2f} bb "
                 f"({'call' if eq_rand > pot_odds else 'fold'} by pot odds; discounted by bets not being random hands)")
        if before > 0:
            L.append(f"MDF (minimum defence) = pot / (pot + bet) = {_pb(before, bb)} / ({_pb(before, bb)} + {_pb(tc, bb)}) = "
                     f"{_p(before / (before + tc))} of your range should continue so the bet can't auto-profit")
        if chosen == "raise" and to:
            risk = to - d["street_invested"]
            L.append(f"Your raise to {_pb(to, bb)} risks {_pb(risk, bb)} to win {_pb(pot, bb)} → pure-bluff breakeven fold rate "
                     f"{_pb(risk, bb)} / ({_pb(risk, bb)} + {_pb(pot, bb)}) = {_p(risk / (risk + pot))}")
    else:
        if chosen == "raise" and to:
            bet = to - d["street_invested"]
            frac = bet / pot if pot else 0
            L.append(f"Bet {_pb(bet, bb)} into {_pb(pot, bb)} = {_p(frac)} of pot")
            L.append(f"Opponent needs {_pb(bet, bb)} / ({_pb(pot, bb)} + 2×{_pb(bet, bb)}) = {_p(bet / (pot + 2 * bet))} equity to call")
            L.append(f"As a pure bluff it must fold ≥ {_pb(bet, bb)} / ({_pb(bet, bb)} + {_pb(pot, bb)}) = {_p(bet / (bet + pot))} to break even")
            if eq_known >= 0.5:
                L.append(f"Value: with {_p(eq_known)} equity you profit from calls; bigger bets vs worse hands that call")
        else:
            b66 = 0.66 * pot
            L.append(f"You checked. A ⅔-pot bet ({_pb(b66, bb)}) would need the opponent to fold "
                     f"{_p(b66 / (b66 + pot))} as a bluff, or to call with worse as a value bet")
            if eq_known > 0.7:
                L.append(f"With {_p(eq_known)} equity a bet is for value: checking gives a free card and misses chips")
            elif eq_known < 0.3:
                L.append(f"With {_p(eq_known)} equity you can only win by bluffing; checking keeps the pot small")
    return L


# ----------------------------------------------------------------- stats
def hand_flags(rec):
    """Boolean/numeric facts about hero in one hand (for aggregate stats)."""
    hero = next(s for s in rec["seats"] if s["is_hero"])
    hi = hero["idx"]
    bb = rec["bb"]
    acts = rec["actions"]
    pre = [a for a in acts if a["street"] == "preflop" and not a["forced"]]
    hero_pre = [a for a in pre if a["seat"] == hi]
    f = {
        "pos": hero["position"], "net_bb": hero["net"] / bb, "hand": hand_class(*hero["cards"]),
        "vpip": any(a["type"] in ("call", "raise") for a in hero_pre),
        "pfr": any(a["type"] == "raise" for a in hero_pre),
        "bets": 0, "raises": 0, "calls": 0,
    }
    decs = [d for d in rec["hero_decisions"] if d["chosen"] is not None]
    pf_decs = [d for d in decs if d["street"] == "preflop"]
    # 3bet opportunity: facing exactly one raise, hero not the raiser
    f["3bet_opp"] = any(d["n_raises_street"] == 1 for d in pf_decs)
    f["3bet"] = any(d["n_raises_street"] == 1 and d["chosen"] == "raise" for d in pf_decs)
    hero_opened = any(d["n_raises_street"] == 0 and d["chosen"] == "raise" for d in pf_decs)
    f["faced_3bet"] = hero_opened and any(d["n_raises_street"] == 2 for d in pf_decs)
    f["fold_to_3bet"] = f["faced_3bet"] and any(d["n_raises_street"] == 2 and d["chosen"] == "fold" for d in pf_decs)
    first = pf_decs[0] if pf_decs else None
    unopened = first is not None and first["n_raises_street"] == 0 and not any(
        a["type"] == "call" for a in pre[: first["n_action"]] if True) and not any(
        a["type"] == "call" for a in acts[: first["n_action"]] if a["street"] == "preflop" and not a["forced"])
    f["ats_opp"] = unopened and hero["position"] in ("CO", "BTN", "SB")
    f["ats"] = f["ats_opp"] and first["chosen"] == "raise"
    hero_folded_pre = any(a["type"] == "fold" for a in hero_pre)
    f["saw_flop"] = (not hero_folded_pre) and len(rec["board"]) >= 3
    flop_decs = [d for d in decs if d["street"] == "flop"]
    pf_agg = rec.get("pf_aggressor")
    f["cbet_opp"] = pf_agg == hi and any(d["current_bet"] == 0 for d in flop_decs)
    f["cbet"] = f["cbet_opp"] and any(d["current_bet"] == 0 and d["chosen"] == "raise" for d in flop_decs)
    f["fcb_opp"] = pf_agg is not None and pf_agg != hi and any(
        d["to_call"] > 0 and d["last_aggressor"] == pf_agg and d["n_raises_street"] == 1 for d in flop_decs)
    f["fcb"] = f["fcb_opp"] and any(
        d["to_call"] > 0 and d["last_aggressor"] == pf_agg and d["n_raises_street"] == 1 and d["chosen"] == "fold"
        for d in flop_decs)
    for a in acts:
        if a["seat"] == hi and a["street"] != "preflop":
            if a["type"] == "bet":
                f["bets"] += 1
            elif a["type"] == "raise":
                f["raises"] += 1
            elif a["type"] == "call":
                f["calls"] += 1
    f["wtsd"] = f["saw_flop"] and rec["showdown"] and not hero["folded"]
    f["wsd"] = f["wtsd"] and hi in rec["winners"]
    f["wwsf"] = f["saw_flop"] and hero["net"] > 0
    return f


def _pct(num, den):
    return round(100.0 * num / den, 1) if den else None


def aggregate(records_with_reviews):
    """records_with_reviews: iterable of (rec, review)."""
    n = 0
    c = Counter()
    pos = defaultdict(lambda: Counter())
    cum = []
    total = 0.0
    tag_counter = Counter()
    by_hand = defaultdict(lambda: [0, 0.0])
    sizes = Counter()
    for rec, rv in records_with_reviews:
        f = hand_flags(rec)
        sizes[rec["n_players"]] += 1
        n += 1
        total += f["net_bb"]
        cum.append(round(total, 2))
        for k in ("vpip", "pfr", "3bet_opp", "3bet", "faced_3bet", "fold_to_3bet", "ats_opp", "ats",
                  "saw_flop", "cbet_opp", "cbet", "fcb_opp", "fcb", "wtsd", "wsd", "wwsf"):
            c[k] += int(bool(f[k]))
        c["bets"] += f["bets"]
        c["raises"] += f["raises"]
        c["calls"] += f["calls"]
        p = pos[f["pos"]]
        p["hands"] += 1
        p["vpip"] += int(f["vpip"])
        p["pfr"] += int(f["pfr"])
        p["net_bb"] += f["net_bb"]
        for t in rv.get("tags", []):
            tag_counter[t] += 1
        c["mistakes"] += rv.get("n_mistakes", 0)
        bh = by_hand[f["hand"]]
        bh[0] += 1
        bh[1] += f["net_bb"]
    stats = {
        "hands": n,
        "net_bb": round(total, 1),
        "bb_per_100": round(total / n * 100, 1) if n else None,
        "vpip": _pct(c["vpip"], n), "pfr": _pct(c["pfr"], n),
        "three_bet": _pct(c["3bet"], c["3bet_opp"]), "three_bet_opp": c["3bet_opp"],
        "fold_to_3bet": _pct(c["fold_to_3bet"], c["faced_3bet"]), "faced_3bet": c["faced_3bet"],
        "ats": _pct(c["ats"], c["ats_opp"]), "ats_opp": c["ats_opp"],
        "cbet": _pct(c["cbet"], c["cbet_opp"]), "cbet_opp": c["cbet_opp"],
        "fold_to_cbet": _pct(c["fcb"], c["fcb_opp"]), "fcb_opp": c["fcb_opp"],
        "af": round((c["bets"] + c["raises"]) / c["calls"], 2) if c["calls"] else None,
        "wtsd": _pct(c["wtsd"], c["saw_flop"]), "saw_flop": c["saw_flop"],
        "wsd": _pct(c["wsd"], c["wtsd"]), "wwsf": _pct(c["wwsf"], c["saw_flop"]),
        "mistakes_per_100": round(c["mistakes"] / n * 100, 1) if n else None,
        "cumulative": cum,
        "positions": {k: {"hands": v["hands"], "vpip": _pct(v["vpip"], v["hands"]),
                          "pfr": _pct(v["pfr"], v["hands"]), "net_bb": round(v["net_bb"], 1),
                          "bb_per_100": round(v["net_bb"] / v["hands"] * 100, 1)}
                      for k, v in sorted(pos.items())},
        "top_mistakes": tag_counter.most_common(6),
        "best_hands": sorted(((k, v[0], round(v[1], 1)) for k, v in by_hand.items()), key=lambda t: -t[2])[:5],
        "worst_hands": sorted(((k, v[0], round(v[1], 1)) for k, v in by_hand.items()), key=lambda t: t[2])[:5],
    }
    stats["table_size"] = sizes.most_common(1)[0][0] if sizes else 6
    stats["targets"] = TARGETS_FULL if stats["table_size"] >= 7 else TARGETS_6MAX
    stats["leaks"] = find_leaks(stats, stats["targets"])
    stats["coach"] = coach(stats, stats["targets"])
    merged = Counter()  # internal keys (also those of older versions) become German only for display
    for t, num in stats["top_mistakes"]:
        merged[tag_de(t)] += num
    stats["top_mistakes"] = merged.most_common()
    return stats


TAG_DE = {"too loose": "zu locker gespielt", "too tight": "zu vorsichtig weggelegt", "limp": "nur mitgegangen statt erhöht",
          "passive": "zu brav", "bad fold": "zu früh aufgegeben", "bad call": "zu teuer mitgegangen", "bluff": "Bluff gegen zu viele",
          "thin raise": "mit mittlerer Hand erhöht", "missed value": "nicht gesetzt, obwohl vorne", "overbet": "zu viel gesetzt"}


def tag_de(tag):
    return TAG_DE.get(tag, "sonstiger Fehler")


def profile(s):
    """One-line read of what kind of player the stats describe."""
    v, p, af, w = s["vpip"], s["pfr"], s["af"], s["wtsd"]
    if v is None or s["hands"] < 30:
        return None
    p = p or 0
    loose = "loose" if v > 30 else "tight" if v < 18 else "medium"
    pre = "passive" if p < 0.55 * v else "aggressive"
    post = "passive" if (af or 0) < 1.5 else "very aggressive" if (af or 0) > 3.5 else "aggressive"
    sd = ", gehst oft bis zum Aufdecken mit" if (w or 0) > 32 else ", gibst oft vor dem Aufdecken auf" if w is not None and w < 20 else ""
    kind = {("loose", "passive"): "Fisch (viele Hände, meist nur mitgehen)", ("loose", "aggressive"): "Druckmacher (viele Hände, oft erhöhen)",
            ("tight", "aggressive"): "Solide (wenige Hände, oft erhöhen)", ("tight", "passive"): "Fels (wenige Hände, wenig Erhöhen)",
            ("medium", "aggressive"): "Ordentlicher Spieler", ("medium", "passive"): "Vorsichtiger Mitgeher"}[(loose, pre)]
    post_de = {"passive": "zurückhaltend", "aggressive": "aktiv", "very aggressive": "sehr aggressiv"}[post]
    return f"{kind}: {v:.0f} % der Hände gespielt, {p:.0f} % davon erhöht; nach dem Flop {post_de}{sd}"


def coach(s, T=None):
    """How a good player at the table would exploit these stats, and what to fix first.
    Returns {"profile", "vs_you": [...], "fixes": [...]}."""
    T = T or TARGETS_6MAX
    vs, fix = [], []
    n = s["hands"]
    if n < 30:
        return {"profile": profile(s), "vs_you": [f"Noch zu wenige Hände für eine Einschätzung: erst {n}, ab 30 geht es, ab 300 werden die Zahlen verlässlich."], "fixes": []}
    tags = dict(s.get("top_mistakes", []))
    v, p, tb, f3, fcb, af, w, wsd, cb, ats = (s[k] for k in ("vpip", "pfr", "three_bet", "fold_to_3bet", "fold_to_cbet", "af", "wtsd", "wsd", "cbet", "ats"))

    def band(key):
        return T[key]

    if v is not None and v > band("vpip")[1]:
        vs.append(f"Du spielst {v:.0f} % aller Hände (Ziel {band('vpip')[0]}–{band('vpip')[1]}). Darunter sind viele schwache, deshalb setzen die Gegner öfter gegen dich und geben seltener auf.")
        fix.append(f"Spiel vor dem Flop weniger Hände, vor allem in früher Position. {tags.get('too loose', 0)} Züge waren zu locker. Jede schwache Hand, die du weglegst, spart Geld.")
    elif v is not None and v < band("vpip")[0]:
        vs.append(f"Du spielst nur {v:.0f} % der Hände: Die Gegner klauen deine Blinds und passen, wenn du erhöhst (du hast dann ja immer etwas).")
        fix.append("Erhöhe in den letzten Positionen (CO, BTN, SB) mit mehr Händen und verteidige den Big Blind gegen kleine Erhöhungen.")
    if v is not None and p is not None and v - p > T["gap"]:
        vs.append(f"Du gehst oft nur mit ({v - p:.0f} Punkte Abstand zwischen gespielt und erhöht). Gegner erhöhen dann, setzen nach den ersten drei offenen Karten gleich wieder und holen sich den Pot.")
        fix.append(f"Erhöhen oder passen, nicht nur mitgehen ({tags.get('limp', 0)} Mal passiert). Wenn die Hand das Spielen wert ist, ist sie auch eine Erhöhung wert.")
    if tb is not None and s["three_bet_opp"] >= 15:
        if tb > band("three_bet")[1]:
            vs.append(f"Du steigerst in {tb:.0f} % der Fälle nach. Die Gegner nehmen das nicht mehr ernst und halten dagegen.")
            fix.append("Steigere nur noch mit starken Händen nach (ab Buben-Paar, Ass-Dame gleiche Farbe, Ass-König), ab und zu mit einem kleinen Ass gleicher Farbe.")
        elif tb < band("three_bet")[0]:
            vs.append(f"Du steigerst nur in {tb:.0f} % der Fälle nach: Gegner erhöhen sorglos und passen, sobald du doch nachsteigerst.")
            fix.append("Steigere öfter nach: mit starken Händen, und als Bluff mit kleinen Assen gleicher Farbe gegen späte Erhöhungen.")
    if f3 is not None and s["faced_3bet"] >= 10:
        if f3 < band("fold_to_3bet")[0]:
            vs.append(f"Wird deine Erhöhung nachgesteigert, passt du nur in {f3:.0f} % der Fälle. Du gehst also mit Händen mit, die oft nichts treffen.")
            fix.append("Gegen Nachsteigern: schwache Hände weglegen, mit Paaren und hohen Karten gleicher Farbe mitgehen, mit Damen-Paar oder besser noch einmal erhöhen.")
        elif f3 > band("fold_to_3bet")[1]:
            vs.append(f"Wird deine Erhöhung nachgesteigert, passt du in {f3:.0f} % der Fälle: Gegner können das mit allem tun und gewinnen.")
            fix.append("Gib seltener auf: mit Paaren ab 7, hohen Karten gleicher Farbe und Nachbarkarten gleicher Farbe mitgehen.")
    if fcb is not None and s["fcb_opp"] >= 15:
        if fcb > band("fold_to_cbet")[1]:
            vs.append(f"Du passt auf dem Flop in {fcb:.0f} % der Fälle, wenn der Erhöher weitersetzt: Er braucht dafür gar keine Hand.")
            fix.append("Geh auf dem Flop mit jedem Paar und jedem halben Blatt mit, manchmal auch mit zwei hohen Karten.")
        elif fcb < band("fold_to_cbet")[0]:
            vs.append(f"Du passt auf dem Flop nur in {fcb:.0f} % der Fälle: Gegner bluffen nicht mehr und setzen nur noch Gutes, deine Aufrufe verlieren.")
            fix.append("Leg kleine Paare und Nieten weg, wenn der Flop zum Erhöher passt; geh mit echten Paaren und halben Blättern mit.")
    if af is not None and s["saw_flop"] >= 20:
        if af < band("af")[0]:
            vs.append(f"Aggressivität {num(af, 2)}: Du gehst viel öfter mit, als du setzt oder erhöhst. Deine starken Hände gewinnen dadurch nur kleine Pötte.")
            fix.append("Setze deine guten Hände selbst: ab dem höchsten Paar in jeder Runde; erhöhe mit starken Händen, statt nur mitzugehen.")
        elif af > band("af")[1]:
            vs.append(f"Aggressivität {num(af, 2)}: Du setzt und erhöhst so viel, dass Gegner dir Fallen stellen.")
            fix.append("Gib auf Turn und River öfter auf, wenn du nichts hast; checke mit mittleren Händen, damit der Pot klein bleibt.")
    if w is not None and s["saw_flop"] >= 20:
        if w > band("wtsd")[1]:
            vs.append(f"Nach dem Flop gehst du in {w:.0f} % der Fälle bis zum Aufdecken (Ziel {band('wtsd')[0]}–{band('wtsd')[1]}): Gegner müssen dich nicht bluffen, du bezahlst auch so.")
            fix.append(f"Passe auf Turn und River öfter, wenn ein ruhiger Spieler groß setzt: Fisch und Opa bluffen fast nie ({tags.get('bad call', 0)} Mal zu teuer mitgegangen).")
        elif w < band("wtsd")[0]:
            vs.append(f"Du kommst nur in {w:.0f} % der Fälle bis zum Aufdecken: Gegner vertreiben dich durch Weitersetzen.")
            fix.append("Geh bei kleinen Einsätzen öfter mit, wenn du das höchste Paar oder ein gutes halbes Blatt hast.")
    if wsd is not None and s["saw_flop"] >= 20 and wsd < band("wsd")[0]:
        vs.append(f"Beim Aufdecken gewinnst du nur in {wsd:.0f} % der Fälle: Du gehst mit geschlagenen Händen mit.")
        fix.append("Frag dich vor dem Mitgehen auf dem River: Welche schlechtere Hand würde so setzen? Gegen ruhige Spieler ein einzelnes Paar bei großem Einsatz weglegen.")
    if cb is not None and s["cbet_opp"] >= 15 and cb > band("cbet")[1]:
        vs.append(f"Du setzt nach deiner Erhöhung auf {cb:.0f} % der Flops weiter: Gegen mehrere Gegner verbrennt das Geld.")
        fix.append("Checke manche Flops: bei mehreren Gegnern, wenn der Tisch nicht zu dir passt, oder wenn du zuerst dran bist.")
    if ats is not None and s["ats_opp"] >= 15 and ats < band("ats")[0]:
        vs.append(f"Du holst dir die Blinds nur in {ats:.0f} % der Gelegenheiten (CO, BTN, SB).")
        fix.append("Haben alle gepasst, erhöhe am Button mit allen halbwegs brauchbaren Karten, besonders gegen Fels und Opa.")
    if not vs:
        vs.append("Keine große Lücke in den Zahlen: Ein guter Spieler würde normal spielen und auf einzelne Fehler warten.")
    if not fix:
        common = ", ".join(f"{tag_de(k)} ({c})" for k, c in s.get("top_mistakes", [])[:3])
        fix.append("Arbeite an einzelnen Fehlern im Rückblick" + (f". Am häufigsten: {common}." if common else "."))
    return {"profile": profile(s), "vs_you": vs, "fixes": fix}


# (low, high) acceptable ranges. Full ring is tighter preflop than 6-max.
TARGETS_6MAX = {
    "vpip": (20, 30), "pfr": (15, 24), "gap": 8, "three_bet": (5, 12), "fold_to_3bet": (40, 65),
    "ats": (33, 55), "cbet": (45, 80), "fold_to_cbet": (35, 60), "af": (1.5, 4), "wtsd": (22, 34),
    "wsd": (48, 60), "wwsf": (42, 50), "label": "6er-Tisch",
}
TARGETS_FULL = {
    "vpip": (15, 24), "pfr": (11, 19), "gap": 7, "three_bet": (4, 10), "fold_to_3bet": (45, 70),
    "ats": (28, 50), "cbet": (45, 80), "fold_to_cbet": (35, 60), "af": (1.5, 4), "wtsd": (22, 32),
    "wsd": (48, 60), "wwsf": (40, 48), "label": "voller Tisch (7–8)",
}


def find_leaks(s, T=None):
    T = T or TARGETS_6MAX
    leaks = []
    n = s["hands"]
    if n < 30:
        return [{"level": "info", "text": f"Erst {n} Hände. Schwachstellen erkennt das Programm ab 30 (verlässlich ab etwa 300)."}]

    def chk(key, opp, min_opp, name, low_msg, high_msg):
        val = s[key]
        lo, hi = T[key]
        if val is None or opp < min_opp:
            return
        if val < lo:
            leaks.append({"level": "leak", "stat": name, "value": val, "target": f"{num(lo)}–{num(hi)}", "text": low_msg})
        elif val > hi:
            leaks.append({"level": "leak", "stat": name, "value": val, "target": f"{num(lo)}–{num(hi)}", "text": high_msg})

    chk("vpip", n, 30, "Hände gespielt", "Vor dem Flop zu vorsichtig: Du legst zu viele spielbare Hände weg.",
        "Vor dem Flop zu locker: Du spielst zu oft schwache Hände.")
    chk("pfr", n, 30, "Vor dem Flop erhöht", "Du erhöhst zu selten: lieber erhöhen als nur mitgehen.",
        "Du erhöhst vor dem Flop zu oft.")
    if s["vpip"] is not None and s["pfr"] is not None and s["vpip"] - s["pfr"] > T["gap"]:
        leaks.append({"level": "leak", "stat": "Nur mitgegangen", "value": round(s["vpip"] - s["pfr"], 1),
                      "target": f"höchstens {T['gap']}", "text": "Vor dem Flop zu brav: zu oft nur mitgehen statt erhöhen."})
    chk("three_bet", s["three_bet_opp"], 15, "Nachgesteigert", "Du steigerst selten nach: tu es mit starken Händen und ab und zu als Bluff.",
        "Du steigerst zu oft nach.")
    chk("fold_to_3bet", s["faced_3bet"], 10, "Nach Nachsteigern gepasst", "Du gibst nach Nachsteigern zu selten auf.",
        "Du gibst nach Nachsteigern zu oft auf.")
    chk("ats", s["ats_opp"], 15, "Blinds angegriffen", "Du greifst die Blinds in den letzten Positionen zu selten an.",
        "Du greifst die Blinds zu oft an.")
    chk("cbet", s["cbet_opp"], 15, "Flop weitergesetzt", "Du hast am Anfang erhöht und setzt nach den ersten drei offenen Karten zu selten wieder.",
        "Du setzt fast immer wieder: checke nach den ersten drei Karten auch mal.")
    chk("fold_to_cbet", s["fcb_opp"], 15, "Auf dem Flop gepasst", "Bei den ersten drei offenen Karten gehst du zu oft mit.",
        "Bei den ersten drei offenen Karten passt du zu oft: geh mit Paaren und halben Blättern mit.")
    chk("af", s["saw_flop"], 20, "Aggressivität", "Nach dem Flop zu brav: viel öfter mitgehen als setzen oder erhöhen.",
        "Nach dem Flop zu aggressiv.")
    chk("wtsd", s["saw_flop"], 20, "Bis zum Aufdecken", "Du gibst nach dem Flop zu oft auf.",
        "Du gehst zu oft bis zum Aufdecken mit.")
    chk("wsd", s["saw_flop"], 20, "Beim Aufdecken gewonnen", "Beim Aufdecken verlierst du oft: Du gehst mit zu schwachen Händen mit.",
        "Du gewinnst beim Aufdecken sehr oft. Vielleicht gibst du vorher zu oft auf.")
    if not leaks:
        leaks.append({"level": "ok", "text": "Keine groben Schwachstellen. Fehler findest du im Rückblick der einzelnen Hände."})
    return leaks
