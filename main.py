#!/usr/bin/env python3
"""Undervisited Radar - projection-first breakout ranker.

Reads each /input/<id>.in snapshot and writes /output/<id>.out with
{"ranked": [...]}: at most 10 eligible game ids (visits < 25,000),
likeliest breakout first.  Deterministic, stdlib only.
"""

import json
import math
import os
import statistics

INPUT_DIR = "/input"
OUTPUT_DIR = "/output"

ELIGIBLE_VISITS = 25000      # a game is undervisited below this
BREAKOUT_TARGET = 100000.0   # visits + next 30 days
TARGET_MARGIN = 1.10         # top projection must clear the target by 10%
PICK_FLOOR = 50000.0         # ignore hopeless projections
MAX_PICKS = 10

AMP = 0.85                   # weight of projected new visits
DECAY = 12.0                 # projection growth halves every 12 days
RATE_CLAMP = 0.22            # max fitted daily log-growth
SPIKE_CAP = 2.0              # cap one day at 2x the live median


def live_days(daily):
    """Drop leading days before the game started (zeros)."""
    i = 0
    n = len(daily)
    while i < n and daily[i] == 0:
        i += 1
    return daily[i:]


def capped(daily):
    """Live daily counts with single-day spikes capped at 2x the median."""
    x = live_days(daily)
    if not x:
        return []
    med = statistics.median(x)
    if med <= 0:
        pos = [v for v in x if v > 0]
        med = statistics.median(pos) if pos else 0
    limit = max(1.0, SPIKE_CAP * med if med > 0 else max(x))
    return [min(v, limit) for v in x]


def log_slope(values):
    """Least-squares slope of log(v+1) over the live days."""
    n = len(values)
    if n < 2:
        return 0.0
    if n == 2:
        return math.log((values[1] + 1.0) / (values[0] + 1.0))
    xs = list(range(n))
    ys = [math.log(v + 1.0) for v in values]
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def projection_factor(rate, days=30):
    """Sum of compounded daily growth, halving the rate every DECAY days."""
    cur = 1.0
    total = 0.0
    for k in range(1, days + 1):
        cur *= math.exp(rate * (0.5 ** ((k - 1) / DECAY)))
        total += cur
    return total


def candidate_projection(game):
    """Projected visits + next 30 days for one eligible game."""
    daily = game.get("daily_visits") or []
    if not isinstance(daily, list):
        daily = []
    nums = []
    for v in daily:
        try:
            nums.append(float(v))
        except (TypeError, ValueError):
            nums.append(0.0)
    visits = float(game.get("visits") or 0)
    c = capped(nums)
    n = len(c)
    if n >= 3:
        base = statistics.median(c[-3:])
    elif n:
        base = c[-1]
    else:
        base = 0.0
    raw = log_slope(c)
    rate = raw * math.sqrt(n / 7.0) if n else 0.0
    rate = max(-RATE_CLAMP, min(RATE_CLAMP, rate))

    fav = float(game.get("favorites") or 0) / max(1.0, visits)
    try:
        age = float(game.get("days_since_release") or 0)
    except (TypeError, ValueError):
        age = 0.0
    if age <= 2:
        age_mult = 0.4
    elif age <= 5:
        age_mult = 0.5
    else:
        age_mult = 1.0

    projected = visits + AMP * base * projection_factor(rate)
    projected *= age_mult
    projected *= 1.0 + 0.7 * fav
    return projected


def platform_trend(games):
    """Median day-over-day-ish growth of established games over the last week."""
    growth = []
    for g in games:
        try:
            visits = float(g.get("visits") or 0)
        except (TypeError, ValueError):
            continue
        if visits < ELIGIBLE_VISITS:
            continue
        daily = g.get("daily_visits") or []
        if not isinstance(daily, list):
            continue
        nums = []
        for v in daily:
            try:
                nums.append(float(v))
            except (TypeError, ValueError):
                nums.append(0.0)
        x = live_days(nums)
        if len(x) >= 8:
            a, b = x[-8], x[-1]
            growth.append((b - a) / max(1.0, a))
    if not growth:
        return 0.0
    return statistics.median(growth)


def rank(snapshot):
    games = snapshot.get("games") or []
    cands = []
    for g in games:
        if not isinstance(g, dict):
            continue
        try:
            visits = float(g.get("visits") or 0)
        except (TypeError, ValueError):
            continue
        if visits >= ELIGIBLE_VISITS:
            continue
        gid = g.get("id")
        if gid is None:
            continue
        cands.append((candidate_projection(g), str(gid)))
    cands.sort(key=lambda t: (-t[0], t[1]))

    med = platform_trend(games)
    top = cands[0][0] if cands else 0.0

    # Platform gate: a shrinking platform with nothing projecting past the
    # target (with margin) means no breakout week.
    if med < 0 and top < BREAKOUT_TARGET * TARGET_MARGIN:
        return []
    if top < BREAKOUT_TARGET * TARGET_MARGIN:
        return []

    # Expected number of breakouts from the platform's own growth.
    k = int(round((med + 0.04) * 40.0)) + 3
    k = max(0, min(MAX_PICKS, k))

    picks = [gid for p, gid in cands if p >= PICK_FLOOR][:k]
    return picks


def main():
    try:
        names = sorted(os.listdir(INPUT_DIR))
    except OSError:
        return
    for name in names:
        if not name.endswith(".in"):
            continue
        src = os.path.join(INPUT_DIR, name)
        try:
            with open(src, "r", encoding="utf-8") as fh:
                snapshot = json.load(fh)
            if not isinstance(snapshot, dict):
                snapshot = {"games": snapshot}
            answer = {"ranked": rank(snapshot)}
        except Exception:
            answer = {"ranked": []}
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        dst = os.path.join(OUTPUT_DIR, name[:-3] + ".out")
        with open(dst, "w", encoding="utf-8") as fh:
            json.dump(answer, fh)


if __name__ == "__main__":
    main()
