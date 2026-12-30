"""Measure how the bots act with each kind of hand after the flop and write range_weights.json.

    python3 -m trainer.calibrate [hands per process] [processes]

Run it again when the bots change.
"""
import json
import random
import sys
from collections import Counter
from multiprocessing import Pool

from .bots import Bot, STYLES, TableMemory
from .game import Game, Seat
from .rangemodel import N_KINDS, STREET_INDEX, TABLE_FILE, action_key, kind

BOARD = {1: 3, 2: 4, 3: 5}


def count(job):
    seed, hands = job
    rng = random.Random(seed)
    random.seed(seed)
    styles = list(STYLES)
    done, could = Counter(), Counter()
    for h in range(hands):
        if h % 500 == 0:  # a new table: other players, nothing remembered
            memory = TableMemory()
            seats = [Seat(0, "Du", 10000, is_hero=True)] + [
                Seat(i, f"{i}", 10000, bot=Bot(rng.choice(styles), rng, memory=memory)) for i in range(1, rng.choice((6, 8, 8, 8)))]
            game = Game(seats, bb=100, rng=rng)
            hero = Bot(rng.choice(styles), rng, memory=memory)
        game.new_hand(reset_stacks=10000)
        while not game.over:
            k, to = hero.decide(game, game.seats[0])
            game.record_hero_choice(k, to)
            game.act(0, k, to)
        rec = game.record
        bet_on = set()
        for a in rec["actions"]:
            st = STREET_INDEX.get(a["street"])
            if st is None:
                continue
            if a["seat"] != 0:
                facing = st in bet_on
                cards = rec["seats"][a["seat"]]["cards"]
                cls = kind(cards[0], cards[1], rec["board"][:BOARD[st]])
                for who in ("all", rec["seats"][a["seat"]]["bot"]):
                    could[(who, st, facing, cls)] += 1
                    done[(who, st, facing, action_key(a, facing), cls)] += 1
            if a["type"] in ("bet", "raise"):
                bet_on.add(st)
    return done, could


def main():
    hands = int(sys.argv[1]) if len(sys.argv) > 1 else 40000
    procs = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    done, could = Counter(), Counter()
    with Pool(procs) as pool:
        for d, c in pool.map(count, [(1000 + i, hands) for i in range(procs)]):
            done += d
            could += c
    table = {}
    for who, st, facing, key in sorted({k[:4] for k in done}):
        if key == "f":
            continue
        # few observations of a kind: lean on what all players do with it
        table.setdefault(who, {})[f"{st}:{key}"] = [
            round((done[(who, st, facing, key, c)] + 50 * (done[("all", st, facing, key, c)] + 0.5) / (could[("all", st, facing, c)] + 100))
                  / (could[(who, st, facing, c)] + 50), 4)
            for c in range(N_KINDS)]
    with open(TABLE_FILE, "w") as f:
        json.dump(table, f, separators=(",", ":"))
    print(sum(v for k, v in could.items() if k[0] == "all"), "bot decisions,", len(table), "tables")


if __name__ == "__main__":
    main()
