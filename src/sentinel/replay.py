"""`sentinel replay`: every session in a range, in order, into a fresh store (#035 items 7 to 12).

    sentinel replay --from YYYY-MM-DD [--to YYYY-MM-DD] [--out DIR]
    python -m sentinel.replay --from YYYY-MM-DD [--to YYYY-MM-DD] [--out DIR]

Each session the calendar lists in the range runs through `runner.run_day()`, the same function
the daily run uses, and then its report is written. Nothing about a day is computed here: the
replay only chooses the days, the folder and the paths.

* `--to` defaults to the newest `combineoi_<ddmmyyyy>.zip` in `data/`.
* The store, its lock and `reports/` go in `data/replay/<from>_<to>/`, or `--out`. The folder
  must be missing or empty, so every replay starts from a fresh store (which also keeps it clear
  of the supersede gap, #022 correction), and it is never, never inside, and never holds the
  live store's folder, `data/store/`.
* No alert is ever sent: the paths carry no `.env`, so each day records `not_configured`
  through the alerts' own path (#033), whatever the daily run's paths say.
* A REFUSED or FAILED day, or a report that could not be written, does not stop the replay.
  Each is listed at the end. Exit 0 if every day COMPLETED and every report was written; 1 if
  any day FAILED or any report failed; 2 if any day was REFUSED and nothing failed, or if the
  whole replay was refused before any day ran.

Written by Claude to Chintamani's decisions in #035, tests first (tests/test_replay.py).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import sys
from dataclasses import dataclass
from pathlib import Path

from sentinel import report, runner
from sentinel.calendar import load_calendar
from sentinel.monitor_inputs import _COMBINEOI
from sentinel.store import BanStateStore

USAGE = "usage: sentinel replay --from YYYY-MM-DD [--to YYYY-MM-DD] [--out DIR]"


class ReplayError(Exception):
    """The whole replay refused before any day ran."""


@dataclass(frozen=True)
class DayResult:
    day: dt.date
    outcome: str          # COMPLETED, REFUSED or FAILED: the run's own outcome
    reason: str           # the run log's reason, or the exception, for anything but COMPLETED
    report: Path | None   # reports/D.md, with D.html beside it; None if it was not written
    report_error: str

    @property
    def is_problem(self) -> bool:
        return self.outcome != "COMPLETED" or bool(self.report_error)


@dataclass(frozen=True)
class ReplayResult:
    first: dt.date
    last: dt.date
    out: Path
    days: tuple[DayResult, ...]

    @property
    def problems(self) -> tuple[DayResult, ...]:
        return tuple(d for d in self.days if d.is_problem)

    @property
    def exit_code(self) -> int:
        if any(d.outcome == "FAILED" or d.report_error for d in self.days):
            return 1
        if any(d.outcome == "REFUSED" for d in self.days):
            return 2
        return 0


# ---------------------------------------------------------------- the days and the folder

def sessions(calendar, first: dt.date, last: dt.date) -> list[dt.date]:
    """Every session from `first` to `last` inclusive, normal or special, in order. Both ends
    must be sessions, and every date between must be in the verified calendar."""
    if first > last:
        raise ReplayError(f"--from {first} is after --to {last}")
    out: list[dt.date] = []
    day = first
    while day <= last:
        try:
            has = calendar.has_session(day)
        except runner.CALENDAR_ERRORS as exc:
            raise ReplayError(str(exc)) from exc
        if day in (first, last) and not has:
            end = "--from" if day == first else "--to"
            raise ReplayError(f"{end} {day} is not a session ({calendar.kind(day).name.lower()})")
        if has:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def newest_combineoi(data: Path) -> dt.date:
    """The newest `combineoi_<ddmmyyyy>.zip` in `data`: the default --to."""
    dates = [dt.date(int(m[3]), int(m[2]), int(m[1]))
             for m in (_COMBINEOI.match(p.name) for p in Path(data).iterdir()) if m] \
        if Path(data).is_dir() else []
    if not dates:
        raise ReplayError(f"no combineoi_<ddmmyyyy>.zip in {data}, so --to has no default")
    return max(dates)


def default_out(data: Path, first: dt.date, last: dt.date) -> Path:
    return Path(data) / "replay" / f"{first.isoformat()}_{last.isoformat()}"


def check_out(out: Path, live_store: Path) -> None:
    """Refuse a folder that is, is inside, or holds the live store's folder, and one that is not
    empty. The live-store test comes first, so an empty data/store/ is refused for what it is."""
    target = Path(out).resolve()
    live = Path(live_store).resolve().parent
    if target == live or live in target.parents or target in live.parents:
        raise ReplayError(f"{out} is, is inside, or holds the live store's folder {live} "
                          f"(data/store/); a replay writes only to a folder of its own")
    if target.exists():
        if not target.is_dir():
            raise ReplayError(f"{out} is a file, not a folder")
        if any(target.iterdir()):
            raise ReplayError(f"{out} is not empty: a replay starts from a fresh store")


def replay_paths(base: runner.RunPaths, out: Path) -> runner.RunPaths:
    """The daily run's paths, with the replay's own store and lock, and no .env (#035 item 9)."""
    return dataclasses.replace(base, store=out / "store" / "sentinel.sqlite",
                               lock=out / "store" / "runner.lock", env_file=None)


# ---------------------------------------------------------------- the replay

def _run_reason(paths: runner.RunPaths, day: dt.date) -> str:
    """The reason the run log gives for D's last run."""
    with BanStateStore(paths.store, load_calendar(paths.calendar)) as store:
        runs = store.runs_for(day)
    return runs[-1].reason if runs else "no run recorded"


def replay(first: dt.date, last: dt.date, base: runner.RunPaths | None = None,
           out: Path | None = None, *, log=print) -> ReplayResult:
    """Run every session from `first` to `last` in order into a fresh store under `out`, writing
    each day's report into `out/reports/`. Continues past every refused or failed day."""
    base = base or runner.RunPaths.default()
    out = Path(out) if out is not None else default_out(base.data, first, last)
    days = sessions(load_calendar(base.calendar), first, last)
    check_out(out, base.store)
    paths = replay_paths(base, out)
    paths.store.parent.mkdir(parents=True, exist_ok=True)
    reports = out / "reports"

    results: list[DayResult] = []
    for day in days:
        # Looked up at call time, so the replay runs whatever run_day() the daily run runs.
        try:
            outcome = runner.run_day(day, paths).name
            reason = "" if outcome == "COMPLETED" else _run_reason(paths, day)
        except Exception as exc:       # noqa: BLE001 - listed at the end, never stops the replay
            outcome, reason = "FAILED", f"{type(exc).__name__}: {exc}"
        try:
            written, report_error = report.write_report(day, paths, reports), ""
        except Exception as exc:       # noqa: BLE001 - listed at the end, never stops the replay
            written, report_error = None, f"{type(exc).__name__}: {exc}"
        results.append(DayResult(day, outcome, reason, written, report_error))
        log(f"{day} {outcome}" + (f": {reason}" if reason else "")
            + (f"; report not written: {report_error}" if report_error else ""))
    return ReplayResult(first, last, out, tuple(results))


def summary(result: ReplayResult) -> str:
    lines = [f"Replayed {len(result.days)} session(s), {result.first} to {result.last}, "
             f"into {result.out}."]
    problems = result.problems
    if not problems:
        lines.append("Outcome: every one COMPLETED, every report written.")
        return "\n".join(lines)
    lines.append(f"{len(problems)} day(s) to look at:")
    for d in problems:
        if d.outcome != "COMPLETED":
            lines.append(f"- {d.day} {d.outcome}: {d.reason}")
        if d.report_error:
            lines.append(f"- {d.day} report not written: {d.report_error}")
    return "\n".join(lines)


# ---------------------------------------------------------------- the command

def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="sentinel replay",
        description="Replay every session in a range, in order, into a fresh store, with each "
                    "day's report. Never sends an alert (DECISIONS.md #035).")
    ap.add_argument("--from", dest="first", required=True, type=dt.date.fromisoformat,
                    metavar="YYYY-MM-DD", help="the first session")
    ap.add_argument("--to", dest="last", type=dt.date.fromisoformat, metavar="YYYY-MM-DD",
                    help="the last session (default: the newest combineoi in data/)")
    ap.add_argument("--out", type=Path, metavar="DIR",
                    help="a missing or empty folder (default: data/replay/<from>_<to>/)")
    return ap


def main(argv: list[str] | None = None, base: runner.RunPaths | None = None) -> int:
    args = _parser().parse_args(argv)
    base = base or runner.RunPaths.default()
    try:
        last = args.last or newest_combineoi(base.data)
        result = replay(args.first, last, base, args.out)
    except ReplayError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(summary(result))
    return result.exit_code


def console() -> int:
    """The `sentinel` console script (#035 item 7). It knows one command, `replay`."""
    argv = sys.argv[1:]
    if not argv or argv[0] != "replay":
        print(USAGE, file=sys.stderr)
        return 2
    return main(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
