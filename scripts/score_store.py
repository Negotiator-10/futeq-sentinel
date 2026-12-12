"""The ban forecast's score, read from a replay's store (#035; the README's 56,972).

    python -I scripts/score_store.py REPLAY_DIR_OR_STORE [--to YYYY-MM-DD]

`score_bans.py` scores NSE's files directly; this scores what the pipeline stored, so a reader
can check the README's second scrip-day count against `sentinel replay`'s own output:

    sentinel replay --from 2025-10-01 --to 2026-11-09
    python -I scripts/score_store.py data/replay/2025-10-01_2026-11-09

* A forecast for session T is **scored** when the store holds both it and T's official state.
* A **transition** is a scored stock-day whose official state at T differs from its official
  state at the session before T in the store: an entry (free to banned) or an exit.
* `--to` leaves out answers after that date.

The store is opened read-only, so scoring can never change it. Exit 0 when every scored
stock-day agrees, 1 when any disagrees (each is listed), 2 when there is no store or nothing in
it is scored.

Written by Claude, tests first (tests/test_score_store.py).
"""

from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Score:
    first_answer: dt.date | None
    last_answer: dt.date | None
    scored: int
    agreed: int
    entries: int
    exits: int
    transitions_right: int
    no_previous: int        # scored, but with no official state the session before
    disagreements: tuple[tuple[dt.date, str, bool, bool], ...]   # (day, symbol, forecast, official)


def store_path(arg: str | Path) -> Path:
    """A replay folder or the store file itself."""
    p = Path(arg)
    return p / "store" / "sentinel.sqlite" if p.is_dir() else p


def _rows(store: Path) -> dict[dt.date, dict[str, tuple[str, int | None, int | None]]]:
    conn = sqlite3.connect(f"{Path(store).resolve().as_uri()}?mode=ro", uri=True)
    try:
        by_day: dict[dt.date, dict[str, tuple[str, int | None, int | None]]] = {}
        for isin, day, symbol, official, forecast in conn.execute(
                "SELECT isin, trade_date, symbol, official, forecast FROM ban_state "
                "ORDER BY trade_date, symbol"):
            by_day.setdefault(dt.date.fromisoformat(day), {})[isin] = (symbol, official, forecast)
        return by_day
    finally:
        conn.close()


def score(store: Path, last: dt.date | None = None) -> Score:
    by_day = _rows(store)
    days = sorted(by_day)
    scored = agreed = entries = exits = right = no_previous = 0
    answers: list[dt.date] = []
    disagreements: list[tuple[dt.date, str, bool, bool]] = []
    for prev, day in zip(days, days[1:]):
        if last is not None and day > last:
            break
        for isin, (symbol, official, forecast) in by_day[day].items():
            if official is None or forecast is None:
                continue
            scored += 1
            answers.append(day)
            if forecast == official:
                agreed += 1
            else:
                disagreements.append((day, symbol, bool(forecast), bool(official)))
            was = by_day[prev].get(isin, (None, None, None))[1]
            if was is None:
                no_previous += 1
            elif was != official:
                entries += bool(official)
                exits += not official
                right += forecast == official
    return Score(min(answers, default=None), max(answers, default=None), scored, agreed,
                 entries, exits, right, no_previous, tuple(disagreements))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="The ban forecast's score, read from a store.")
    ap.add_argument("store", help="a replay folder, or its store/sentinel.sqlite")
    ap.add_argument("--to", dest="last", type=dt.date.fromisoformat,
                    help="leave out answers after this date")
    args = ap.parse_args(argv)
    store = store_path(args.store)
    if not store.is_file():
        print(f"REFUSED: no store at {store}", file=sys.stderr)
        return 2
    s = score(store, args.last)
    if s.scored == 0:
        print(f"REFUSED: nothing scored in {store}", file=sys.stderr)
        return 2
    print(f"store: {store}")
    print(f"answers {s.first_answer} to {s.last_answer}: "
          f"{s.agreed:,} of {s.scored:,} scored stock-days agree")
    print(f"{s.entries + s.exits} transitions ({s.entries} entries, {s.exits} exits), "
          f"{s.transitions_right} forecast correctly")
    if s.no_previous:
        print(f"{s.no_previous} scored stock-day(s) with no official state the session before, "
              f"so not judged as transitions")
    for day, symbol, forecast, official in s.disagreements:
        print(f"DISAGREE {day} {symbol}: forecast {'banned' if forecast else 'free'}, "
              f"NSE {'banned' if official else 'free'}")
    return 0 if not s.disagreements else 1


if __name__ == "__main__":
    raise SystemExit(main())
