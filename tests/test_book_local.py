"""The synthetic prop book on NSE's real files: row 7, case by case, against the design (#032).

Local only: skipped without `data/book/expected.csv`, which, like the book itself, stays out of
git (#032 item 7). The expected cases are Chintamani's design - which checks breach, with which
cause, on which day, and which days refuse - with the exact share figures worked out by plain
arithmetic from his lot sizes, NSE's MWPL and NSE's published delta factors. No NSE value is
written in this file: every number the assertions use is read from `expected.csv`.

Each book day is run once, in date order, with the project's real paths and config, into a
temporary store, so nothing reaches `data/store/`.

Plumbing, by Claude, 19 Nov 2026, written before the first run of the book.

`SENTINEL_BOOK_EXPECTED` points the module at another expected file, for the positive control:
a copy with one case changed on purpose must make exactly that case fail.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel import runner
from sentinel.calendar import load_calendar
from sentinel.runner import RunOutcome, RunPaths
from sentinel.store import BanStateStore, RefusalStage, StageStatus

REPO = Path(__file__).resolve().parents[1]
EXPECTED = Path(os.environ.get("SENTINEL_BOOK_EXPECTED",
                               REPO / "data" / "book" / "expected.csv"))
LIMITS = "single_stock.entity_limits."


def _load() -> list[dict]:
    if not EXPECTED.is_file():
        return []
    with EXPECTED.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["day"] = dt.date.fromisoformat(r["day"])
    return rows


ROWS = _load()
CHECKS = [r for r in ROWS if r["kind"] == "check"]
REFUSED = [r for r in ROWS if r["kind"] == "refused"]
CHECKED_DAYS = sorted({r["day"] for r in CHECKS})
DAYS = sorted({r["day"] for r in ROWS})

pytestmark = pytest.mark.skipif(
    not ROWS, reason="needs data/book/expected.csv and NSE's files in data/, which stay out "
                     "of git (#032 item 7, #010 addendum)")


def _case_id(r: dict) -> str:
    return f"{r['day']}-{r['holder']}-{r['symbol']}-{r['limit']}"


@pytest.fixture(scope="module")
def book_run(tmp_path_factory):
    """Run every book day once, in order, into a temporary store."""
    tmp = tmp_path_factory.mktemp("book_run")
    # env_file=None: the book run must never read the real .env and send real alerts (#033).
    paths = dataclasses.replace(RunPaths.default(), env_file=None, store=tmp / "sentinel.sqlite",
                                lock=tmp / "runner.lock")
    outcomes = {day: runner.run_day(day, paths) for day in DAYS}
    return paths, outcomes


@pytest.fixture()
def store(book_run):
    paths, _ = book_run
    with BanStateStore(paths.store, load_calendar(paths.calendar)) as s:
        yield s


# ---------------------------------------------------------------- every day

@pytest.mark.parametrize("day", DAYS, ids=str)
def test_every_book_day_completes(book_run, day):
    # Row 7 never stops the run, even when it refuses the whole stage (#016 addendum 2).
    _, outcomes = book_run
    assert outcomes[day] is RunOutcome.COMPLETED


# ---------------------------------------------------------------- checked days

@pytest.mark.parametrize("day", CHECKED_DAYS, ids=str)
def test_row7_checked_exactly_the_designed_checks(store, day):
    """The stored checks are the designed set: none missing, none extra, nothing not checked,
    and no row 7 refusal on the day."""
    assert store.stages_ran(day).get(RefusalStage.ROW7) is StageStatus.CHECKED
    result = store.row7_result(day)
    got = {(c.holder_id, c.isin, c.limit_key) for c in result.checks}
    want = {(r["holder"], r["isin"], LIMITS + r["limit"]) for r in CHECKS if r["day"] == day}
    assert got == want
    assert result.not_checked == ()
    assert [r for r in store.refusals(day) if r.stage is RefusalStage.ROW7] == []


@pytest.mark.parametrize("case", CHECKS, ids=_case_id)
def test_row7_case(store, case):
    """One designed check: its verdict, its cause, and its figures to the share."""
    [c] = [c for c in store.row7_result(case["day"]).checks
           if (c.holder_id, c.isin, c.limit_key)
           == (case["holder"], case["isin"], LIMITS + case["limit"])]
    assert c.permitted is (case["permitted"] == "true")
    assert (c.cause.value if c.cause is not None else "") == case["cause"]
    assert Decimal(c.gross_futeq) == Decimal(case["gross_shares"])
    assert Decimal(c.limit_shares) == Decimal(case["limit_shares"])
    assert Decimal(c.excess_shares) == Decimal(case["excess_shares"])
    assert case["reason_contains"] in c.reason


# ---------------------------------------------------------------- refused days

@pytest.mark.parametrize("case", REFUSED, ids=lambda r: str(r["day"]))
def test_row7_refused_the_whole_stage(store, case):
    day = case["day"]
    assert store.stages_ran(day).get(RefusalStage.ROW7) is StageStatus.REFUSED
    refusals = [r for r in store.refusals(day) if r.stage is RefusalStage.ROW7]
    assert len(refusals) == 1, refusals
    assert refusals[0].subject == ""                        # the whole stage, not one scrip
    assert refusals[0].reason.startswith(case["reason_contains"])
    assert store.row7_result(day).checks == ()


# ---------------------------------------------------------------- the penalty stage (#033)
#
# `expected_penalties.csv` sits beside `expected.csv`, worked out by plain arithmetic from its
# breaches and the CM bhavcopies' EQ closes, sharing no code with the engine. Like it, it stays
# out of git. `SENTINEL_BOOK_PENALTIES` points at another copy, for the positive control.

PENALTIES_FILE = Path(os.environ.get("SENTINEL_BOOK_PENALTIES",
                                     REPO / "data" / "book" / "expected_penalties.csv"))


def _load_penalties() -> list[dict]:
    if not PENALTIES_FILE.is_file():
        return []
    with PENALTIES_FILE.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["day"] = dt.date.fromisoformat(r["day"])
    return rows


PENALTIES = _load_penalties()


@pytest.mark.parametrize("day", CHECKED_DAYS, ids=str)
def test_the_penalty_stage_priced_exactly_the_designed_breaches(store, day):
    if not PENALTIES:
        pytest.skip("needs data/book/expected_penalties.csv")
    assert store.stages_ran(day).get(RefusalStage.PENALTY) is StageStatus.CHECKED
    assert [r for r in store.refusals(day) if r.stage is RefusalStage.PENALTY] == []
    result = store.penalty_result(day)
    assert result.not_priced == ()
    assert {(p.holder_id, p.isin) for p in result.penalties} == {
        (r["holder"], r["isin"]) for r in PENALTIES if r["day"] == day}
    assert store.row6_bases(day) == () and store.row6_not_valued(day) == ()


@pytest.mark.parametrize("case", PENALTIES, ids=lambda r: f"{r['day']}-{r['holder']}-{r['symbol']}")
def test_penalty_case(store, case):
    """One designed penalty: the limits, the excess used, the close, every figure, the bound and
    the cause."""
    [p] = [p for p in store.penalty_result(case["day"]).penalties
           if (p.holder_id, p.isin) == (case["holder"], case["isin"])]
    assert p.limits_breached == tuple(sorted(LIMITS + k for k in case["limits_breached"].split(";")))
    assert p.limit_key == LIMITS + case["limit_used"]
    assert p.excess_shares == Decimal(case["excess_shares"])
    assert p.close == Decimal(case["close"])
    assert p.amount.value == Decimal(case["value"])
    assert p.amount.one_percent == Decimal(case["one_percent"])
    assert p.amount.penalty == Decimal(case["penalty"])
    assert p.amount.bound.value == case["bound"]
    assert p.cause.value == case["cause"]


@pytest.mark.parametrize("case", REFUSED, ids=lambda r: str(r["day"]))
def test_a_day_row_7_refused_refuses_the_penalty_stage(store, case):
    day = case["day"]
    assert store.stages_ran(day).get(RefusalStage.PENALTY) is StageStatus.REFUSED
    [r] = [r for r in store.refusals(day) if r.stage is RefusalStage.PENALTY]
    assert (r.subject, r.reason) == ("", runner.ROW7_NOT_CHECKED)
