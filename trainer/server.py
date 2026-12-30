"""Zero-dependency HTTP server (stdlib only). Serves the UI and a JSON API.

    python -m trainer.server [--port 8787] [--db hands.sqlite]
"""
import argparse
import copy
import json
import os
import pickle
import random
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from . import basics, coach, ranges, report, walk
from .game import Game, Seat
from .bots import Bot, STYLES, STYLE_INFO, KNOBS, TableMemory, clean_overrides
from .analysis import RULES, review_hand, regrade, aggregate, hand_flags
from .cards import card_str, hand_class, num
from .db import DB

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
# Ready-made line-ups (7 bots for an 8-handed table; shorter tables take the first seats).
TABLE_PRESETS = {
    "live12": {"label": "Kneipenrunde", "desc": "Typischer kleiner Tisch: Fisch, Mitgeher, Opa, Student, Stammspieler, Zocker und Fels.",
               "bots": ["fish", "station", "omc", "theory", "tag", "gambler", "nit"]},
    "students": {"label": "Uni-Runde", "desc": "Vor allem Mathe-Studenten, dazu ein Fels und ein Fisch.",
                 "bots": ["theory", "theory", "lag", "tag", "theory", "nit", "fish"]},
    "soft": {"label": "Leichte Heimrunde", "desc": "Fische, Mitgeher, ein Zocker, ein Opa: übe, starke Hände zu setzen.",
             "bots": ["fish", "station", "gambler", "omc", "fish", "station", "fish"]},
    "tough": {"label": "Harte Gegner", "desc": "Nur Studenten und Stammspieler: übe, dich nicht ausnutzen zu lassen.",
              "bots": ["theory", "tag", "lag", "theory", "tag", "lag", "nit"]},
    "online": {"label": "Online-Mix", "desc": "Solide, Druck, Fisch, Wilder, Fels.",
               "bots": ["tag", "lag", "fish", "maniac", "nit", "tag", "fish"]},
}
DEFAULT_CFG = {
    "players": 8,
    "stack_bb": 100,
    # each bot: a style key, or {"style": key, "params": {knob: value}} (knobs in bots.KNOBS)
    "bots": list(TABLE_PRESETS["live12"]["bots"]),
    # practice: everyone restarts at stack_bb every hand.
    # cash: stacks carry over; hero auto-rebuys when busted and can top up between hands; a bot without
    #       chips is out until the hero seats a new player.
    "mode": "cash",
    "carry_over": True,  # stored settings without this mark were made when practice was the default
    "reveal_all": True,
}

# what has to survive a reload of the page (Android drops background tabs)
SESSION_KEYS = ("cfg", "game", "memory", "last_review", "last_coach", "last_hand_id", "replace_id", "session_start",
                "session_hands", "session_net", "session_buyins", "session_topups", "notices", "undo_stack")


class App:
    def __init__(self, db_path):
        self.db = DB(db_path)
        self.lock = threading.Lock()
        self.cfg = dict(DEFAULT_CFG)
        self.rng = random.Random()
        self.game = None
        self.last_review = None
        self.last_coach = None
        self.last_hand_id = None
        self.session_start = time.time()
        self.session_hands = 0
        self.session_net = 0
        self.lan_urls = []  # set by main() when serving on all interfaces
        self.replace_id = None
        self.session_file = None if db_path == ":memory:" else db_path + ".session"
        if not self.load_session():
            self.new_table(self.cfg)
            self.save_session()

    def save_session(self):
        if not self.session_file:
            return
        with open(self.session_file + ".tmp", "wb") as f:
            pickle.dump({k: getattr(self, k) for k in SESSION_KEYS}, f)
        os.replace(self.session_file + ".tmp", self.session_file)

    def load_session(self):
        if not self.session_file or not os.path.exists(self.session_file):
            return False
        try:  # our own file; one written by an older version may no longer fit, then start fresh
            with open(self.session_file, "rb") as f:
                data = pickle.load(f)
            for k in SESSION_KEYS:
                setattr(self, k, data[k])
            if not self.cfg.get("carry_over"):  # once: stacks carry over now; practice stays selectable
                self.cfg = {**self.cfg, "mode": "cash", "carry_over": True}
            self.rng = self.game.rng
            self.state()
            return True
        except Exception:  # noqa
            self.replace_id = None
            return False

    # ------------------------------------------------------------ table
    def new_table(self, cfg):
        c = dict(DEFAULT_CFG)
        c.update({k: v for k, v in cfg.items() if k in DEFAULT_CFG})
        if "mode" not in cfg and "reset_stacks" in cfg:  # legacy key
            c["mode"] = "practice" if cfg["reset_stacks"] else "cash"
        if c["mode"] not in ("practice", "cash"):
            c["mode"] = "cash"
        c["carry_over"] = True
        n = max(2, min(8, int(c["players"])))
        c["stack_bb"] = max(10, min(500, int(c["stack_bb"])))
        stack = c["stack_bb"] * 100
        bots = []
        for b in list(c["bots"]):
            if isinstance(b, str):
                b = {"style": b}
            if not isinstance(b, dict):
                continue
            st = b.get("style") if b.get("style") in STYLES else "tag"
            bots.append({"style": st, "params": clean_overrides(b.get("params"))})
        while len(bots) < n - 1:
            bots.append({"style": "tag", "params": {}})
        self.memory = TableMemory()  # what the new table has seen of you: nothing yet
        seats = [Seat(0, "Du", stack, is_hero=True)]
        for i in range(1, n):
            b = bots[i - 1]
            seats.append(Seat(i, f"{STYLES[b['style']]['label']} {i}", stack,
                              bot=Bot(b["style"], self.rng, memory=self.memory, overrides=b["params"])))
        self.cfg = c
        self.cfg["players"] = n
        self.cfg["bots"] = bots[: n - 1]
        self.game = Game(seats, bb=100, rng=self.rng)
        self.session_start = time.time()
        self.session_hands = 0
        self.session_net = 0
        self.session_buyins = 1
        self.session_topups = 0
        self.notices = []
        self.last_review = None
        self.last_hand_id = None
        self.last_coach = None
        self._deal()

    def _buyin(self):
        return int(self.cfg["stack_bb"]) * 100

    def _need_player(self):
        return self.cfg["mode"] == "cash" and not any(s.stack > 0 for s in self.game.seats if not s.is_hero)

    def seat_player(self, idx):
        """A new player of the seat's configured type takes a free seat; dealt in from the next hand."""
        g = self.game
        if not g.over:
            raise ValueError("Ein neuer Spieler kommt zwischen zwei Händen dazu")
        if not 0 < idx < g.n or g.seats[idx].stack > 0:
            raise ValueError("Dieser Platz ist nicht frei")
        b, seat = self.cfg["bots"][idx - 1], g.seats[idx]
        seat.bot = Bot(b["style"], self.rng, memory=self.memory, overrides=b["params"])
        seat.stack = self._buyin()
        seat.reset_hand()
        seat.out = seat.folded = True  # not part of the hand on screen
        seat.position = ""
        self.memory.seat.pop(idx, None)  # nothing is known about the new one
        self.notices = [f"{seat.name} ist neu am Tisch: {seat.stack // g.bb} bb"]
        return self.state()

    def _deal(self):
        if self.game.hand_no and self._need_player():
            raise ValueError("Alle Gegner sind raus. Tippe auf einen freien Platz und setz einen neuen Spieler.")
        self.undo_stack = []
        self.replace_id = None
        g = self.game
        buyin = self._buyin()
        self.notices = []
        self.last_coach = None
        if self.cfg["mode"] == "practice":
            g.new_hand(reset_stacks=buyin)
        else:
            for s in g.seats:
                if s.is_hero:
                    if s.stack < g.bb:  # busted: automatic rebuy
                        s.stack += buyin
                        self.session_buyins += 1
                        self.notices.append(f"Pleite. Neu eingekauft (Nr. {self.session_buyins - 1}): +{buyin // g.bb} bb")
            g.new_hand()
        if g.over:  # everyone folded to hero's blind before acting (rare: all-in blinds)
            self._finish()

    def topup(self):
        g = self.game
        if not g.over:
            raise ValueError("Auffüllen geht nur zwischen zwei Händen")
        if self.cfg["mode"] != "cash":
            raise ValueError("Auffüllen geht nur im Cashgame")
        hero = g.seats[0]
        add = self._buyin() - hero.stack
        if add <= 0:
            raise ValueError("Dein Stapel ist schon voll")
        hero.stack += add
        self.session_topups += 1
        self.notices = [f"Aufgefüllt: +{num(add / g.bb)} bb auf {num(hero.stack / g.bb)} bb"]
        return self.state()

    def _finish(self):
        rec = self.game.record
        self.last_review = review_hand(rec)
        self.last_hand_id = self.db.save_hand(rec, self.last_review, self.replace_id)
        self.replace_id = None
        self.memory.observe(hand_flags(rec), rec)
        hero = rec["seats"][0]
        self.session_hands += 1
        self.session_net += hero["net"]

    # ------------------------------------------------------------ api
    def act(self, kind, to):
        g = self.game
        if g.over:
            raise ValueError("Die Hand ist vorbei, teile die nächste aus")
        if g.to_act != 0:
            raise ValueError("Du bist nicht dran")
        kind, to = g.act(0, kind, int(to or 0)) if False else (kind, to)
        # record intent then apply (act() normalizes illegal choices)
        legal = g.legal_actions(g.seats[0])
        if kind == "fold" and legal["check"]:
            kind = "check"
        if kind == "raise" and not legal["raise"]:
            kind = "call" if legal["call"] else "check"
        if kind == "raise":
            to = int(max(legal["min_raise_to"], min(legal["max_raise_to"], int(to or 0))))
        self.undo_stack.append(self._snapshot())
        g = self.game
        g.record_hero_choice(kind, to if kind == "raise" else None)
        self.last_coach = self._coach_now()  # before the bots move on
        g.act(0, kind, to)
        if g.over:
            self._finish()
        return self.state()

    def _snapshot(self):
        # game and table memory in one deepcopy: the bots' references to the memory and the shared RNG stay linked
        game, memory = copy.deepcopy((self.game, self.memory))
        return game, memory, self.last_coach, self.session_hands, self.session_net

    def undo(self):
        """Back to the hero's previous decision in this hand: same cards, same bots, same dice.
        A finished hand is taken out again, so one deal counts once and keeps its number."""
        if not self.undo_stack:
            raise ValueError("Es gibt nichts zurückzunehmen")
        if self.game.over and self.last_hand_id:
            self.db.delete(self.last_hand_id)
            self.replace_id, self.last_hand_id, self.last_review = self.last_hand_id, None, None
        self.game, self.memory, self.last_coach, self.session_hands, self.session_net = self.undo_stack.pop()
        self.rng = self.game.rng
        self.notices = []
        return self.state()

    def _coach_now(self):
        """Verdict for the decision just made, without touching any opponent card."""
        g = self.game
        d = g.hero_decisions[-1]
        hero = g.seats[0]
        seen = list(g.actions[: d["n_action"]])
        styles = {s.idx: s.bot.style for s in g.seats if s.bot}
        if d["street"] == "preflop":
            hand = hand_class(*hero.cards)
            sit, opener_pos, n_limp = ranges.classify_preflop(seen, hero.idx, lambda i: g.seats[i].position)
            n_dealt = g.record["n_players"]
            rec_act, _ = ranges.recommend(hand, ranges.chart_position(hero.position, n_dealt), sit, opener_pos, n_limp)
            simple = coach.preflop(hand, d, d["chosen"], rec_act, sit, n_limp, g.bb, actions=seen,
                                   positions={s.idx: s.position for s in g.seats},
                                   hero_pos=hero.position, opener_pos=opener_pos, styles=styles, n_players=n_dealt)
            simple["rules"] = basics.preflop(hand, hero.position, n_dealt, sit, opener_pos, n_limp, rec_act)
        else:
            simple = coach.postflop(list(hero.cards), d, d["chosen"], seen, g.bb, styles)
            simple["rules"] = basics.postflop(list(hero.cards), d, hero.position, g.record["n_players"], simple, seen, g.bb, styles)
        # the situation as it was at this moment: what "copy for an AI" hands on
        done = [{"is_hero": s.is_hero, "position": s.position, "name": s.name, "idx": s.idx} for s in g.seats]
        return {**simple, "chosen": d["chosen"], "street": d["street"],
                "tisch": [card_str(c) for c in d["board"]], "pot": num(d["pot"] / g.bb),
                "verlauf": [walk.act_text(a, done[a["seat"]], g.bb) for a in seen]}

    def next_hand(self):
        if not self.game.over:
            raise ValueError("Die Hand läuft noch")
        self._deal()
        return self.state()

    def state(self):
        g = self.game
        st = g.state(reveal_all=self.cfg["reveal_all"])
        st["cfg"] = self.cfg
        # the same number as in the history
        st["hand_no"] = self.last_hand_id if g.over and self.last_hand_id else self.replace_id or self.db.next_id()
        st["coach"] = self.last_coach
        st["can_undo"] = bool(self.undo_stack)
        st["need_player"] = g.over and self._need_player()
        st["styles"] = {k: {"label": v["label"], **STYLE_INFO[k]} for k, v in STYLES.items()}
        st["knobs"] = KNOBS
        st["style_defaults"] = {k: {kn["key"]: v[kn["key"]] for kn in KNOBS} for k, v in STYLES.items()}
        st["table_presets"] = TABLE_PRESETS
        st["review"] = self.last_review if g.over else None
        st["hand_id"] = self.last_hand_id if g.over else None
        elapsed = max(1.0, time.time() - self.session_start)
        hero = g.seats[0]
        st["session"] = {
            "hands": self.session_hands, "net_bb": round(self.session_net / g.bb, 1),
            "hands_per_hour": round(self.session_hands / elapsed * 3600),
            "total_hands": self.db.count(),
            "mode": self.cfg["mode"], "stack_bb": round(hero.stack / g.bb, 1),
            "buyin_bb": int(self.cfg["stack_bb"]), "buyins": self.session_buyins, "topups": self.session_topups,
            "can_topup": bool(g.over and self.cfg["mode"] == "cash" and hero.stack < self._buyin()),
        }
        st["notices"] = list(self.notices)
        st["lan_urls"] = self.lan_urls
        st["read"] = {"labels": self.memory.labels(), **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.memory.read().items()}}
        if g.over and g.record:
            st["result"] = {
                "hero_net_bb": round(g.record["seats"][0]["net"] / g.bb, 2),
                "winners": g.record["winners"],
                "board": st["board"],
                "seats": [{"idx": s["idx"], "name": s["name"], "net_bb": round(s["net"] / g.bb, 2),
                           "hand_name": s["hand_name"], "folded": s["folded"],
                           "cards": [card_str(c) for c in s["cards"]]}
                          for s in g.record["seats"]],
            }
            st.update(line=walk.result_line(g.record), best=walk.winning_cards(g.record),
                      winners=walk.real_winners(g.record), pot=walk.shown_pot([s["invested"] for s in g.record["seats"]]))
        return st

    def coach_report(self, budget=0.3):
        """The text for an AI coach. Hands graded by older rules are graded again first, `budget` seconds
        per call, so the page can show progress and stays usable: {"done", "total"} until {"text"}."""
        stale = self.db.stale_ids(RULES)
        stop = time.time() + budget
        k = 0
        for hid in stale:
            h = self.db.get_hand(hid)
            self.db.update_review(hid, regrade(h["raw"], h["review"]))
            k += 1
            if time.time() >= stop:
                break
        total = self.db.count()
        if k < len(stale):
            return {"done": total - len(stale) + k, "total": total}
        return {"text": report.build(self.db.all_raw())}

    def stats(self):
        return aggregate((rec, rv) for _, rec, rv in self.db.all_raw())


def dispatch(app, method, url, body=None):
    """Pure JSON API router, shared by the HTTP server and the single-file browser
    build (where Python runs in the page via Pyodide and JS calls this directly).

    url: path with optional query string. body: dict or JSON text (POST).
    Returns (status, payload); payload is JSON-serialisable.
    """
    u = urlparse(url)
    q = parse_qs(u.query)
    path = u.path
    if isinstance(body, (str, bytes)):
        body = json.loads(body or "{}")
    body = body or {}
    try:
        if method == "GET":
            if path == "/api/state":
                with app.lock:
                    return 200, app.state()
            if path == "/api/stats":
                return 200, app.stats()
            if path == "/api/hands":
                return 200, app.db.list_hands(int(q.get("limit", ["100"])[0]), int(q.get("offset", ["0"])[0]))
            if path.startswith("/api/hand/"):
                h = app.db.get_hand(int(path.rsplit("/", 1)[1]))
                if h:
                    # always graded with the current rules: hands stored earlier carry English or outdated texts
                    rec = h["raw"]
                    h["review"] = review_hand(rec)
                    app.db.update_review(h["id"], h["review"])
                    h["analysis"] = walk.analyze(rec, h["review"])
                    h["replay"] = walk.replay(rec, h["review"])
                    h["raw"] = walk.localize(rec)
                return (200, h) if h else (404, {"error": "nicht gefunden"})
            if path == "/api/export":
                return 200, [{"id": i, "hand": r, "review": rv} for i, r, rv in app.db.all_raw()]
            return 404, {"error": "not found"}
        if method == "POST":
            with app.lock:
                if path == "/api/coachreport":  # POST: it writes grades, and the browser build saves after POSTs
                    return 200, app.coach_report()
                if path == "/api/clear":
                    app.db.clear()
                    app.last_hand_id = app.replace_id = app.last_review = None
                    app.save_session()
                    return 200, {"ok": True}
                if path == "/api/act":
                    st = app.act(body.get("action"), body.get("to", 0))
                elif path == "/api/undo":
                    st = app.undo()
                elif path == "/api/next":
                    st = app.next_hand()
                elif path == "/api/seat":
                    st = app.seat_player(int(body.get("idx", -1)))
                elif path == "/api/topup":
                    st = app.topup()
                elif path == "/api/new_table":
                    app.new_table(body)
                    st = app.state()
                else:
                    return 404, {"error": "unknown endpoint"}
                app.save_session()
                return 200, st
        return 405, {"error": "method not allowed"}
    except ValueError as e:
        return 400, {"error": str(e)}
    except Exception as e:  # noqa
        import traceback
        traceback.print_exc()
        return 500, {"error": str(e)}


def dispatch_text(app, method, url, body_text=""):
    """dispatch() for the browser build: returns '<3-digit status><json>' as one string,
    which crosses the Python/JS boundary without proxy objects."""
    code, payload = dispatch(app, method, url, body_text)
    return "%03d%s" % (code, json.dumps(payload))


class Handler(BaseHTTPRequestHandler):
    app: App = None

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200, extra_headers=()):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        fp = os.path.normpath(os.path.join(STATIC, path.lstrip("/")))
        if not fp.startswith(STATIC) or not os.path.isfile(fp):
            self.send_error(404)
            return
        ctype = {"html": "text/html", "js": "application/javascript", "css": "text/css"}.get(fp.rsplit(".", 1)[-1], "application/octet-stream")
        with open(fp, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path)
        code, payload = dispatch(self.app, "GET", self.path)
        extra = [("Content-Disposition", "attachment; filename=poker_hands.json")] if u.path == "/api/export" and code == 200 else []
        return self._json(payload, code, extra)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(body or b"{}")
        except ValueError as e:
            return self._json({"error": f"bad JSON: {e}"}, 400)
        code, payload = dispatch(self.app, "POST", self.path, body)
        return self._json(payload, code)


def lan_ips():
    """This machine's IPv4 addresses, most likely home-network one first.
    Reads the interface list (ifconfig / ip); falls back to a UDP route probe (sends nothing)."""
    import re
    import subprocess
    import socket
    ips = []
    for cmd in (["ifconfig"], ["ip", "-4", "-o", "addr"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        ips = re.findall(r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", out)
        if ips:
            break
    if not ips:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                sk.connect(("10.255.255.255", 1))
                ips = [sk.getsockname()[0]]
        except OSError:
            return []

    def rank(ip):
        a, b = (int(x) for x in ip.split(".")[:2])
        if ip.startswith("192.168.") or a == 10 or (a == 172 and 16 <= b <= 31):
            return 0  # home / office network
        if a == 100 and 64 <= b <= 127:
            return 2  # VPN (Tailscale-style) range: reachable only by VPN peers
        return 1

    seen, out = set(), []
    for ip in ips:
        if ip.startswith(("127.", "169.254.")) or ip in seen:
            continue
        seen.add(ip)
        out.append(ip)
    return sorted(out, key=rank)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to allow phones on the same Wi-Fi")
    ap.add_argument("--db", default=os.path.join(os.path.dirname(STATIC), "hands.sqlite"))
    a = ap.parse_args()
    Handler.app = App(a.db)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Poker trainer: http://127.0.0.1:{a.port}  (db: {a.db})")
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        Handler.app.lan_urls = [f"http://{ip}:{a.port}" for ip in lan_ips()]
        for u in Handler.app.lan_urls:
            print(f"On your phone (same Wi-Fi): {u}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
