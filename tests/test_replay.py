"""`sentinel replay` (#035 items 7 to 12), on the synthetic window, so CI runs every test here.

    item 7   a `sentinel` console script, and `python -m sentinel.replay` with the same main()
    item 8   every session in the range, in order, through runner.run_day(), then its report;
             --to defaults to the newest combineoi on disk; it continues past a REFUSED or
             FAILED day, lists each at the end, and exits non-zero
    item 9   it never sends an alert: env_file is None whatever the base paths say
    item 11  its own store, lock and reports/ under data/replay/<from>_<to>/ or --out; it refuses
             a folder that is not empty, and any path that is, is inside, or holds data/store/

Written by Claude, tests first, to Chintamani's decisions in #035.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from sentinel import replay as rp
from sentinel import report, runner
from sentinel.calendar import load_calendar
from sentinel.store import BanStateStore, RunOutcome
from tests.test_runner import synthetic_paths

REPO = Path(__file__).resolve().parents[1]
OCT11, OCT12, OCT13, OCT14 = (dt.date(2026, 10, d) for d in (11, 12, 13, 14))
WINDOW_DAYS = [OCT12, OCT13, OCT14]


@pytest.fixture
def base(tmp_path) -> runner.RunPaths:
    """The synthetic window as the daily run would see it, with its live store in its own
    folder, `live/`, as data/store/ is in the real tree."""
    paths = synthetic_paths(tmp_path)
    live = tmp_path / "live"
    return dataclasses.replace(paths, store=live / "sentinel.sqlite", lock=live / "runner.lock")


def quiet(*_args, **_kwargs):
    pass


def outcomes(result: rp.ReplayResult) -> dict[dt.date, str]:
    return {d.day: d.outcome for d in result.days}


# -- the sessions ------------------------------------------------------------------------


def test_sessions_are_the_calendars_in_order_with_holidays_out_and_muhurat_in():
    cal = load_calendar()
    assert rp.sessions(cal, dt.date(2026, 11, 6), dt.date(2026, 11, 11)) == [
        dt.date(2026, 11, 6), dt.date(2026, 11, 8), dt.date(2026, 11, 9), dt.date(2026, 11, 11)]


def test_one_session_is_a_range():
    assert rp.sessions(load_calendar(), OCT13, OCT13) == [OCT13]


@pytest.mark.parametrize("first,last,needle", [
    (dt.date(2026, 11, 7), dt.date(2026, 11, 9), "2026-11-07"),     # a Saturday as --from
    (dt.date(2026, 11, 6), dt.date(2026, 11, 10), "2026-11-10"),    # a holiday as --to
    (dt.date(2026, 11, 9), dt.date(2026, 11, 6), "after"),          # --from after --to
])
def test_a_range_that_does_not_start_and_end_on_sessions_is_refused(first, last, needle):
    with pytest.raises(rp.ReplayError, match=needle):
        rp.sessions(load_calendar(), first, last)


# -- --to's default, and where the replay writes ------------------------------------------


def test_the_newest_combineoi_on_disk_is_the_default_last_day(base):
    (base.data / "combineoi_deleq_15102026.zip").write_bytes(b"")     # not a daily file
    (base.data / "combineoi_16102026 (1).zip").write_bytes(b"")       # a stray copy
    assert rp.newest_combineoi(base.data) == OCT14


def test_no_combineoi_on_disk_is_refused(tmp_path):
    with pytest.raises(rp.ReplayError, match="combineoi"):
        rp.newest_combineoi(tmp_path)


def test_the_default_folder_is_data_replay_from_to():
    data = Path("somewhere") / "data"
    assert rp.default_out(data, dt.date(2025, 10, 1), dt.date(2026, 11, 9)) == \
        data / "replay" / "2025-10-01_2026-11-09"


def test_a_missing_or_empty_folder_is_accepted(tmp_path):
    live = tmp_path / "data" / "store" / "sentinel.sqlite"
    rp.check_out(tmp_path / "new", live)
    (tmp_path / "empty").mkdir()
    rp.check_out(tmp_path / "empty", live)


def test_a_folder_that_is_not_empty_is_refused(tmp_path):
    out = tmp_path / "used"
    out.mkdir()
    (out / "anything.txt").write_text("x", encoding="utf-8")
    with pytest.raises(rp.ReplayError, match="not empty"):
        rp.check_out(out, tmp_path / "data" / "store" / "sentinel.sqlite")


@pytest.mark.parametrize("where", ["the store folder", "inside it", "above it"])
def test_the_live_store_is_never_the_replays_folder(tmp_path, where):
    """Refused for being the live store, even while data/store/ is empty, as it is today."""
    live_dir = tmp_path / "data" / "store"
    live_dir.mkdir(parents=True)
    out = {"the store folder": live_dir, "inside it": live_dir / "replay",
           "above it": tmp_path / "data"}[where]
    with pytest.raises(rp.ReplayError, match="data/store|live store"):
        rp.check_out(out, live_dir / "sentinel.sqlite")


def test_the_replays_paths_are_its_own_and_carry_no_env_file(tmp_path, base):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=123:abc\nTELEGRAM_CHAT_ID=1\n", encoding="utf-8")
    out = tmp_path / "out"
    paths = rp.replay_paths(dataclasses.replace(base, env_file=env), out)
    assert paths.env_file is None
    assert paths.store == out / "store" / "sentinel.sqlite"
    assert paths.lock == out / "store" / "runner.lock"
    # Everything it reads is the daily run's own.
    for field in ("data", "rules", "calendar", "book", "book_config", "monitors_config",
                  "expiries", "circulars", "reading"):
        assert getattr(paths, field) == getattr(base, field), field


# -- the replay itself, on the synthetic window -------------------------------------------


def test_the_window_replays_into_its_own_store_with_a_report_per_day(tmp_path, base):
    out = tmp_path / "out"
    result = rp.replay(OCT12, OCT14, base, out, log=quiet)
    assert outcomes(result) == {d: "COMPLETED" for d in WINDOW_DAYS}
    assert result.problems == () and result.exit_code == 0
    for day in WINDOW_DAYS:
        md = out / "reports" / f"{day.isoformat()}.md"
        assert md.is_file() and md.with_suffix(".html").is_file()
        assert [d.report for d in result.days if d.day == day] == [md]
    with BanStateStore(out / "store" / "sentinel.sqlite", load_calendar(base.calendar)) as store:
        for day in WINDOW_DAYS:
            assert store.runs_for(day)[-1].outcome is RunOutcome.COMPLETED
    assert not base.store.exists() and not base.store.parent.exists(), "touched the live store"


def test_it_runs_each_session_once_in_order_through_run_day(tmp_path, base, monkeypatch):
    calls = []

    def fake_run(day, paths):
        calls.append((day, paths.store, paths.env_file))
        return RunOutcome.COMPLETED

    monkeypatch.setattr(runner, "run_day", fake_run)
    monkeypatch.setattr(report, "write_report", lambda day, paths, out_dir: out_dir / "r.md")
    out = tmp_path / "out"
    rp.replay(OCT12, OCT14, base, out, log=quiet)
    assert calls == [(d, out / "store" / "sentinel.sqlite", None) for d in WINDOW_DAYS]


def test_it_never_sends_an_alert_even_with_a_configured_env(tmp_path, base, network_attempts):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=123:abc\nTELEGRAM_CHAT_ID=1\n", encoding="utf-8")
    out = tmp_path / "out"
    rp.replay(OCT12, OCT14, dataclasses.replace(base, env_file=env), out, log=quiet)
    with BanStateStore(out / "store" / "sentinel.sqlite", load_calendar(base.calendar)) as store:
        for day in WINDOW_DAYS:
            assert [r.status for r in store.alert_records(day)] == ["not_configured"], day
    assert network_attempts == []


def test_a_folder_that_is_not_empty_runs_nothing(tmp_path, base, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    (out / "old.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(runner, "run_day", lambda *a: pytest.fail("ran a day"))
    with pytest.raises(rp.ReplayError, match="not empty"):
        rp.replay(OCT12, OCT14, base, out, log=quiet)


def test_the_default_folder_is_used_when_no_out_is_given(base):
    result = rp.replay(OCT12, OCT13, base, None, log=quiet)
    assert result.out == base.data / "replay" / "2026-10-12_2026-10-13"
    assert (result.out / "store" / "sentinel.sqlite").is_file()


def test_it_continues_past_a_refused_day_and_lists_it(tmp_path, base):
    (base.data / "combineoi_13102026.zip").unlink()       # the whole run refuses without it
    result = rp.replay(OCT12, OCT14, base, tmp_path / "out", log=quiet)
    assert [d.day for d in result.days] == WINDOW_DAYS     # 14 Oct still ran
    assert outcomes(result)[OCT13] == "REFUSED"
    assert "combineoi" in result.days[1].reason
    assert [d.day for d in result.problems] == [OCT13]
    assert result.exit_code == 2


def test_it_continues_past_a_failed_day_and_lists_it(tmp_path, base, monkeypatch):
    real = runner.compute_day

    def planted(paths, day, *args, **kwargs):
        if day == OCT13:
            raise RuntimeError("planted failure")
        return real(paths, day, *args, **kwargs)

    monkeypatch.setattr(runner, "compute_day", planted)
    result = rp.replay(OCT12, OCT14, base, tmp_path / "out", log=quiet)
    assert outcomes(result) == {OCT12: "COMPLETED", OCT13: "FAILED", OCT14: "COMPLETED"}
    assert "planted failure" in result.days[1].reason
    assert [d.day for d in result.problems] == [OCT13]
    assert result.exit_code == 1


def test_a_report_that_fails_is_listed_and_the_replay_goes_on(tmp_path, base, monkeypatch):
    real = report.write_report

    def planted(day, paths, out_dir):
        if day == OCT12:
            raise RuntimeError("planted report failure")
        return real(day, paths, out_dir)

    monkeypatch.setattr(report, "write_report", planted)
    result = rp.replay(OCT12, OCT14, base, tmp_path / "out", log=quiet)
    assert outcomes(result) == {d: "COMPLETED" for d in WINDOW_DAYS}
    first = result.days[0]
    assert first.report is None and "planted report failure" in first.report_error
    assert [d.day for d in result.problems] == [OCT12]
    assert result.exit_code == 1


def test_a_failure_outranks_a_refusal_in_the_exit_code(tmp_path, base, monkeypatch):
    (base.data / "combineoi_12102026.zip").unlink()
    real = runner.compute_day

    def planted(paths, day, *args, **kwargs):
        if day == OCT14:
            raise RuntimeError("planted failure")
        return real(paths, day, *args, **kwargs)

    monkeypatch.setattr(runner, "compute_day", planted)
    result = rp.replay(OCT12, OCT14, base, tmp_path / "out", log=quiet)
    assert [d.day for d in result.problems] == [OCT12, OCT14]
    assert result.exit_code == 1


def test_the_summary_names_each_problem_day_its_outcome_and_reason(tmp_path, base):
    (base.data / "combineoi_13102026.zip").unlink()
    result = rp.replay(OCT12, OCT14, base, tmp_path / "out", log=quiet)
    text = rp.summary(result)
    assert "3 session(s)" in text and "1 day(s) to look at" in text
    listed = [line for line in text.splitlines() if line.startswith("- ")]
    assert len(listed) == 1 and listed[0].startswith("- 2026-10-13 REFUSED:")   # problems only
    assert "combineoi" in listed[0]


def test_the_summary_says_so_when_every_day_completed(tmp_path, base):
    text = rp.summary(rp.replay(OCT12, OCT13, base, tmp_path / "out", log=quiet))
    assert "2 session(s)" in text and "every one COMPLETED" in text


# -- the command ---------------------------------------------------------------------------


def test_main_replays_the_range_and_prints_the_summary(tmp_path, base, capsys):
    out = tmp_path / "out"
    code = rp.main(["--from", "2026-10-12", "--to", "2026-10-14", "--out", str(out)], base=base)
    printed = capsys.readouterr().out
    assert code == 0
    assert str(out) in printed and "every one COMPLETED" in printed


def test_main_defaults_to_to_the_newest_combineoi(tmp_path, base, capsys):
    code = rp.main(["--from", "2026-10-13", "--out", str(tmp_path / "out")], base=base)
    assert code == 0
    assert "2026-10-13 to 2026-10-14" in capsys.readouterr().out


def test_main_refuses_a_bad_folder_and_runs_nothing(tmp_path, base, monkeypatch, capsys):
    out = tmp_path / "out"
    out.mkdir()
    (out / "old.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(runner, "run_day", lambda *a: pytest.fail("ran a day"))
    code = rp.main(["--from", "2026-10-12", "--out", str(out)], base=base)
    assert code == 2
    assert "REFUSED" in capsys.readouterr().err


def test_main_requires_from(base):
    with pytest.raises(SystemExit):
        rp.main([], base=base)


def test_the_console_script_takes_replay_and_passes_the_rest_on(monkeypatch):
    seen = []
    monkeypatch.setattr(rp, "main", lambda argv=None, base=None: seen.append(argv) or 0)
    monkeypatch.setattr(sys, "argv", ["sentinel", "replay", "--from", "2026-10-12"])
    assert rp.console() == 0
    assert seen == [["--from", "2026-10-12"]]


@pytest.mark.parametrize("argv", [["sentinel"], ["sentinel", "run", "2026-10-12"]])
def test_the_console_script_knows_only_replay(monkeypatch, capsys, argv):
    monkeypatch.setattr(rp, "main", lambda *a, **k: pytest.fail("called main"))
    monkeypatch.setattr(sys, "argv", argv)
    assert rp.console() == 2
    assert "usage: sentinel replay" in capsys.readouterr().err


def test_pyproject_declares_the_sentinel_command():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["scripts"]["sentinel"] == "sentinel.replay:console"


def test_python_dash_m_runs_the_same_main():
    done = subprocess.run([sys.executable, "-m", "sentinel.replay", "--help"],
                          capture_output=True, text=True, cwd=REPO, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "--from" in done.stdout and "--out" in done.stdout
