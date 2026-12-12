"""Are two replays of the real year the same? (#035 items 13 to 16)

    python -I scripts/check_reproducible.py --from YYYY-MM-DD [--to YYYY-MM-DD] [--work DIR]

In order, stopping at the first refusal:

1. Refuses a dirty working tree: README results come only from clean runs (#019 item 7).
2. Refuses a work folder that is not empty, or that is, is inside or holds data/store/. The
   default is data/replay/repro_<from>_<to>/, gitignored like the rest of data/.
3. Refuses if PYTHONHASHSEED 1 and 2 hash a probe string alike, since the two processes would
   then not differ.
4. Runs `python -m sentinel.replay` twice, into WORK/a with PYTHONHASHSEED=1 and WORK/b with 2,
   each a process of its own and never with -I, which would ignore the seed.
5. Checks every run in both stores was made at HEAD from a clean tree.
6. The planted control: a copy of b with one stored value and one report line changed must
   differ from a in exactly those two places. If not, the check cannot fail, and says so.
7. Compares a and b (sentinel.reproduce.compare) and prints every difference.

Exit 0 when the two replays are the same, 1 when they differ or the control fails, 2 when it
refused before comparing. Neither replay sends an alert (#035 item 9). About 15 to 20 minutes a
replay for the whole year on this laptop (#035 outcome).

Written by Claude to Chintamani's decisions in #035, tests first (tests/test_reproduce.py).
"""

from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sentinel import replay  # noqa: E402
from sentinel import reproduce as rx  # noqa: E402
from sentinel.runner import RunPaths  # noqa: E402


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True,
                          check=True).stdout.strip()


def _git_status() -> str:
    return _git("status", "--porcelain")


def _replay(out: Path, seed: int, first: dt.date, last: dt.date) -> int:
    return rx.replay_process([sys.executable, "-m", "sentinel.replay", "--from", str(first),
                              "--to", str(last), "--out", str(out)], seed, REPO)


def _runs_not_clean_at(folder: Path, head: str) -> list[str]:
    cols, rows = rx.dump_store(rx.store_of(folder))["run_log"]
    day, code, dirty = cols.index("trade_date"), cols.index("code_version"), cols.index("dirty")
    return [f"{folder.name}: {r[day]} ran at {r[code][:7]}, dirty={bool(r[dirty])}"
            for r in rows if r[code] != head or r[dirty]]


def main(argv: list[str] | None = None, *, git_status=_git_status, run_replay=_replay) -> int:
    ap = argparse.ArgumentParser(description="Two replays of a range, compared (#035).")
    ap.add_argument("--from", dest="first", required=True, type=dt.date.fromisoformat)
    ap.add_argument("--to", dest="last", type=dt.date.fromisoformat)
    ap.add_argument("--work", type=Path)
    args = ap.parse_args(argv)
    base = RunPaths.default()

    status = git_status()
    if status:
        print("REFUSED: the working tree is dirty; commit first, so the replays' footers can say "
              "clean (#019 item 7):\n" + status, file=sys.stderr)
        return 2
    try:
        last = args.last or replay.newest_combineoi(base.data)
        work = args.work or base.data / "replay" / f"repro_{args.first}_{last}"
        replay.check_out(work, base.store)
    except replay.ReplayError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if rx.hash_of_probe(1) == rx.hash_of_probe(2):
        print("REFUSED: PYTHONHASHSEED 1 and 2 hash the probe alike, so the two processes would "
              "not differ", file=sys.stderr)
        return 2

    a, b = work / "a", work / "b"
    for folder, seed in ((a, 1), (b, 2)):
        t0 = time.perf_counter()
        code = run_replay(folder, seed, args.first, last)
        print(f"replay {folder.name}, PYTHONHASHSEED={seed}: exit {code}, "
              f"{time.perf_counter() - t0:.0f} s")

    head = _git("rev-parse", "HEAD")
    unclean = _runs_not_clean_at(a, head) + _runs_not_clean_at(b, head)
    if unclean:
        print("NOT USABLE: runs not made at HEAD from a clean tree:", *unclean, sep="\n  ")
        return 1

    problems = rx.planted_control(a, b, work / "control")
    if problems:
        print("PLANTED CONTROL FAILED:", *problems, sep="\n  ")
        return 1
    print("planted control: a changed stored value and a changed report line were both found")

    found = rx.compare(a, b)
    if found:
        print(f"NOT REPRODUCIBLE: {len(found)} difference(s)")
        for d in found:
            print(f"  {d.where}: {d.detail}")
        return 1
    dump = rx.dump_store(rx.store_of(a))
    rows = sum(len(r) for _c, r in dump.values())
    reports = len(list((a / "reports").iterdir()))
    print(f"REPRODUCIBLE: {args.first} to {last} at {head[:7]}, clean. {len(dump)} tables, "
          f"{rows:,} rows and {reports} report files the same; only run ids and times differ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
