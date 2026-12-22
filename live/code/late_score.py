"""Since-joined tables: score each metric that joined the live track after the dynamic board started, next to every
dynamic-board metric, on the games that tip off after it joined.

  python live/code/late_score.py                          every late metric in live/snapshots/late.json
  python live/code/late_score.py --only prism             one of them
  python live/code/late_score.py --through 2026-12-31     only games through that date

A late metric's table is the dynamic board restricted to the games after its join time (joined_utc in late.json),
with the late metric added as one more ranked row. Same scorer (daily_score.score_board), same same-games rule (a game
counts only if every ranked metric, the late one included, has a value saved before its tip-off), same two views, same
tests. The dynamic board itself is not changed: the late metric is still left out of it (paths.DAILY_PENDING).

Which board a late metric joins (late.json "board"): "preseason" (a preseason forecast: scored next to every
preseason-board metric's frozen file) or "dynamic" (scored next to every dynamic-board metric's ratings as saved each
morning). Two kinds of late metric (late.json "kind"):
  fixed   one file saved once (a preseason projection), fingerprinted in late.json: <HIB_RATINGS>/late/<id>.csv, used
          unchanged for every game after joined_utc
  daily   saved each morning with the others (live/snapshots/daily/<date>.json, key daily_key); joined_utc is the first
          morning it was saved

Writes <HIB_WORK>/runs/late_<id>/ and late_<id>_established/ (results.json, games.csv, picks.csv, centered.json);
publish.py late turns them into live/results/late_<id>*.json.
"""
import argparse
import json
import shutil
import sys

import pandas as pd

from daily_score import load_snapshots, score_board, sha256
from paths import DAILY_DROPPED, DAILY_PENDING, DATA, FROZEN_DROPPED, RATINGS, RUNS, SEASON, SNAPSHOTS, VIEWS


def late_metrics():
    return json.loads((SNAPSHOTS / "late.json").read_text(encoding="utf-8"))["metrics"]


def stems(k):
    """{view: run folder} for late metric k: late_<k> (full forecast) and late_<k>_established."""
    return {v: f"late_{k}" if v == "full" else f"late_{k}_{v}" for v in VIEWS["daily"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated late metric ids (default: all in late.json)")
    ap.add_argument("--through", help="score only games through this date (YYYY-MM-DD)")
    args = ap.parse_args()
    late = late_metrics()
    ids = args.only.split(",") if args.only else list(late)
    base = load_snapshots()
    if args.through:
        base = {d: v for d, v in base.items() if d <= args.through}
    pending_keys = {e.get("daily_key", k) for k, e in late.items()} | set(DAILY_PENDING)
    pre_man = json.loads((SNAPSHOTS / "preseason.json").read_text())
    pre_keys = [m for m in pre_man["metrics"] if m not in FROZEN_DROPPED]
    pre_saved = pd.Timestamp(pre_man["saved_at_utc"])
    game_days = sorted(pd.read_csv(DATA / f"games_{SEASON}.csv").date.unique())
    for k in ids:
        e = late[k]
        joined = pd.Timestamp(e.get("scored_from_utc", e["joined_utc"]))   # scored_from: earlier days, labeled backfill
        for s in stems(k).values():
            shutil.rmtree(RUNS / s, ignore_errors=True)       # no stale table if this metric has no games yet
        snaps = {}
        if e["kind"] == "fixed":
            f = RATINGS / "late" / f"{k}.csv"
            if not f.exists() or sha256(f) != e["sha256"]:
                sys.exit(f"{f} is missing or does not match its fingerprint in late.json")
            ratings = pd.read_csv(f).set_index("nba_id").rating
        first_day = joined.tz_convert("America/New_York").strftime("%Y-%m-%d")
        # Other late entries on the same board whose scoring starts on or before this one's are scored in this table too
        # (they cover its whole window, so no game is lost); a later one is left out rather than shrink the table.
        also = [o for o, oe in late.items() if o != k and oe.get("board", "dynamic") == e.get("board", "dynamic")
                and oe["kind"] == "daily" and pd.Timestamp(oe.get("scored_from_utc", oe["joined_utc"])) <= joined]
        if e.get("board") == "preseason":         # every preseason-board metric at its frozen file, the late one added
            if e["kind"] != "fixed":
                sys.exit(f"{k}: a preseason late entry must be a fixed file")
            pre = {}
            for m in pre_keys:
                f = RATINGS / "preseason" / f"{m}.csv"
                if not f.exists() or sha256(f) != pre_man["metrics"][m]["sha256"]:
                    sys.exit(f"{f} is missing or does not match its published fingerprint")
                pre[m] = pd.read_csv(f).set_index("nba_id").rating
            snaps = {d: {**{m: (pre[m], pre_saved, "archived") for m in pre_keys}, k: (ratings, joined, "saved")}
                     for d in game_days if d >= first_day and (not args.through or d <= args.through)}
            try:
                score_board(snaps, sorted(pre_keys) + [k], stems(k), args.through, board="late", after=joined)
            except SystemExit as x:
                print(f"late {k}: {x}")
            continue
        for day, entries in base.items():
            if day < first_day:
                continue
            entries = {m: v for m, v in entries.items() if m not in pending_keys}
            if e["kind"] == "fixed":
                entries[k] = (ratings, joined, "saved")
            else:
                entries[k] = base[day].get(e["daily_key"], (None, None, "missing"))
            for o in also:                        # other late entries that cover this table's whole window
                entries[o] = base[day].get(late[o]["daily_key"], (None, None, "missing"))
            snaps[day] = entries
        if not snaps:
            print(f"late {k}: no snapshot days since it joined ({e['joined_utc']})")
            continue
        names = sorted(set.union(*(set(v) for v in snaps.values())) - set(DAILY_DROPPED) - pending_keys | {k} | set(also))
        try:
            score_board(snaps, names, stems(k), args.through, board="late", after=joined)
        except SystemExit as x:        # score_board exits when no game is left (e.g. joined this morning)
            print(f"late {k}: {x}")


if __name__ == "__main__":
    main()
