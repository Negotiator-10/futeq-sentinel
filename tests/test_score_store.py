"""`scripts/score_store.py`: the ban forecast's score, read from a replay's store.

A forecast for session T is scored when the store holds both it and T's official state. A
transition is a scored stock-day whose official state at T differs from its official state at
the session before T in the store: an entry (free to banned) or an exit (banned to free).

The synthetic window, replayed, gives a known answer: on 13 Oct its seven scrips are scored,
ENTRYCO enters and RELEASECO exits, and 14 Oct (no ban list) is not scored. Hand-built stores
cover what the window cannot: a disagreement, a missed transition, a cut-off date, and a stock
with no official state the session before.

Written by Claude, tests first, for the README (#035).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

from sentinel import replay as rp
from tests.test_replay import quiet
from tests.test_runner import synthetic_paths

REPO = Path(__file__).resolve().parents[1]
OCT12, OCT13, OCT14 = dt.date(2026, 10, 12), dt.date(2026, 10, 13), dt.date(2026, 10, 14)


def _script():
    spec = importlib.util.spec_from_file_location("score_store", REPO / "scripts" / "score_store.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module     # a dataclass resolves its annotations through it
    spec.loader.exec_module(module)
    return module


ss = _script()


@pytest.fixture(scope="module")
def window(tmp_path_factory) -> Path:
    """The synthetic window replayed into its own folder; returns the replay folder."""
    tmp = tmp_path_factory.mktemp("score")
    (tmp / "base").mkdir()
    base = synthetic_paths(tmp / "base")
    result = rp.replay(OCT12, OCT14, base, tmp / "out", log=quiet)
    assert result.exit_code == 0
    return tmp / "out"


def make_store(path: Path, rows: list[tuple]) -> Path:
    """A store holding only ban_state's scored columns: (isin, date, symbol, official, forecast)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("CREATE TABLE ban_state (isin TEXT, trade_date TEXT, symbol TEXT, "
                     "official INTEGER, forecast INTEGER, PRIMARY KEY (isin, trade_date)) "
                     "WITHOUT ROWID")
        conn.executemany("INSERT INTO ban_state VALUES (?, ?, ?, ?, ?)", rows)
    conn.close()
    return path


D1, D2, D3 = "2026-01-01", "2026-01-02", "2026-01-05"


def two_days() -> list[tuple]:
    """Three stocks over D1 and D2: A stays free, B enters, C exits; every forecast right."""
    rows = {
        ("A", D1): (0, None), ("B", D1): (0, None), ("C", D1): (1, None),
        ("A", D2): (0, 0),    ("B", D2): (1, 1),    ("C", D2): (0, 0),
    }
    return [(isin, day, f"SYM{isin}", off, fc) for (isin, day), (off, fc) in rows.items()]


# -- the synthetic window ---------------------------------------------------------------------


def test_the_window_scores_its_seven_scrips_and_one_entry_and_one_exit(window):
    s = ss.score(ss.store_path(window))
    assert (s.scored, s.agreed) == (7, 7)
    assert (s.entries, s.exits, s.transitions_right) == (1, 1, 2)
    assert (s.first_answer, s.last_answer) == (OCT13, OCT13)     # 14 Oct has no official state
    assert s.disagreements == () and s.no_previous == 0


def test_the_command_prints_the_counts_and_exits_0(window, capsys):
    assert ss.main([str(window)]) == 0
    out = capsys.readouterr().out
    assert "7 of 7 scored stock-days agree" in out
    assert "2 transitions (1 entries, 1 exits), 2 forecast correctly" in out


def test_a_replay_folder_and_its_store_file_are_the_same_argument(window):
    assert ss.store_path(window) == ss.store_path(window / "store" / "sentinel.sqlite")


def test_the_store_is_read_and_never_written(window):
    store = ss.store_path(window)
    before = hashlib.sha256(store.read_bytes()).hexdigest()
    ss.score(store)
    ss.main([str(window)])
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before
    assert not Path(str(store) + "-journal").exists() and not Path(str(store) + "-wal").exists()


# -- hand-built stores ------------------------------------------------------------------------


def test_every_forecast_right_counts_both_transitions(tmp_path):
    s = ss.score(make_store(tmp_path / "s.sqlite", two_days()))
    assert (s.scored, s.agreed, s.entries, s.exits, s.transitions_right) == (3, 3, 1, 1, 2)
    assert (s.first_answer, s.last_answer) == (dt.date(2026, 1, 2), dt.date(2026, 1, 2))


def test_a_missed_entry_is_a_disagreement_and_a_wrong_transition(tmp_path, capsys):
    rows = [r if r[:2] != ("B", D2) else ("B", D2, "SYMB", 1, 0) for r in two_days()]
    store = make_store(tmp_path / "s.sqlite", rows)
    s = ss.score(store)
    assert (s.scored, s.agreed, s.entries, s.transitions_right) == (3, 2, 1, 1)
    assert s.disagreements == ((dt.date(2026, 1, 2), "SYMB", False, True),)
    assert ss.main([str(store)]) == 1
    out = capsys.readouterr().out
    assert "2026-01-02 SYMB" in out and "DISAGREE" in out


def test_a_false_alarm_is_a_disagreement_but_not_a_transition(tmp_path):
    rows = [r if r[:2] != ("A", D2) else ("A", D2, "SYMA", 0, 1) for r in two_days()]
    s = ss.score(make_store(tmp_path / "s.sqlite", rows))
    assert (s.agreed, s.entries, s.exits) == (2, 1, 1)
    assert s.disagreements == ((dt.date(2026, 1, 2), "SYMA", True, False),)


def test_unscored_rows_are_left_out(tmp_path):
    rows = two_days() + [("D", D2, "SYMD", None, 1),      # a forecast with no official state
                         ("E", D2, "SYME", 0, None)]      # an official state with no forecast
    s = ss.score(make_store(tmp_path / "s.sqlite", rows))
    assert s.scored == 3


def test_to_cuts_off_later_answers(tmp_path):
    rows = two_days() + [("A", D3, "SYMA", 1, 1), ("B", D3, "SYMB", 1, 1), ("C", D3, "SYMC", 0, 0)]
    store = make_store(tmp_path / "s.sqlite", rows)
    later = ss.score(store)
    assert (later.scored, later.entries, later.last_answer) == (6, 2, dt.date(2026, 1, 5))
    cut = ss.score(store, last=dt.date(2026, 1, 2))
    assert (cut.scored, cut.entries, cut.last_answer) == (3, 1, dt.date(2026, 1, 2))


def test_a_stock_new_on_the_answer_day_is_scored_but_not_a_transition(tmp_path):
    rows = two_days() + [("F", D2, "SYMF", 1, 1)]         # no official state on D1
    s = ss.score(make_store(tmp_path / "s.sqlite", rows))
    assert (s.scored, s.entries, s.no_previous) == (4, 1, 1)


def test_a_missing_store_is_refused(tmp_path, capsys):
    assert ss.main([str(tmp_path / "nothing")]) == 2
    assert "no store" in capsys.readouterr().err


def test_a_store_with_nothing_scored_is_refused(tmp_path, capsys):
    store = make_store(tmp_path / "s.sqlite", [("A", D1, "SYMA", 0, None)])
    assert ss.main([str(store)]) == 2
    assert "nothing scored" in capsys.readouterr().err
