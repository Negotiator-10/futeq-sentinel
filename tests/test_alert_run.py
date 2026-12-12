"""The alert after a run (#033 items 8 to 12): the inputs read from the store, the duplicate
check, the record in `alert_sent`, the runner's call, the report footer and the CLI. By Claude,
19 Nov 2026, written before the code, on row 7's synthetic window (tests/test_runner_row7.py):
H1 over its 10% of QUIETCO on 13 Oct by 20,000 shares, priced at Rs 20,000 with a Rs 100 close.

No test reaches the network: the transport is injected, or `alerts.requests_transport` is
replaced, and conftest.py fails any test that opens a socket. The token is made up.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sqlite3

import pytest

from sentinel import alerts, runner
from sentinel.alerts import AlertStatus, alert_inputs, send_for_day
from sentinel.store import RunOutcome, StoreError
from tests.test_alert_sender import CHAT, TOKEN, Recorder
from tests.test_runner import open_store, synthetic_paths
from tests.test_runner_penalty import write_cm
from tests.test_runner_row7 import D13, QUIET, row7_paths


def configured(paths, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT}\n", encoding="utf-8")
    return dataclasses.replace(paths, env_file=env)


@pytest.fixture
def default_transport(monkeypatch):
    """Replace the real transport, so a run's own alert is recorded here, never sent."""
    t = Recorder()
    monkeypatch.setattr(alerts, "requests_transport", t)
    return t


@pytest.fixture
def ran(tmp_path, default_transport):
    """13 Oct run, with no .env: the run's own alert is recorded as not configured."""
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    return paths


def statuses(paths, day=D13):
    with open_store(paths) as store:
        return [r.status for r in store.alert_records(day)]


# -- RunPaths ---------------------------------------------------------------------------------


def test_the_real_paths_read_the_repos_env_and_a_tests_paths_read_none(tmp_path):
    assert runner.RunPaths.default().env_file == runner.REPO_ROOT / ".env"
    assert synthetic_paths(tmp_path).env_file is None       # a test never reads the real .env


# -- the inputs -------------------------------------------------------------------------------


def test_the_inputs_hold_the_days_results(ran):
    with open_store(ran) as store:
        got = alert_inputs(store, D13, ran)
    assert got.outcome is RunOutcome.COMPLETED and got.reason == ""
    assert [(c.holder_id, c.isin) for c in got.row7_breaches] == [("H1", QUIET)]
    assert [(p.holder_id, p.isin) for p in got.penalties.penalties] == [("H1", QUIET)]
    assert got.symbol_of[QUIET] == "QUIETCO"
    assert got.official is not None and got.forecast is not None
    assert {c.source for c in got.circulars} == {"NSE", "NSE Clearing", "SEBI"}


def test_a_day_with_no_run_has_no_inputs(tmp_path):
    paths = row7_paths(tmp_path)
    with open_store(paths) as store:
        with pytest.raises(LookupError):
            alert_inputs(store, D13, paths)


# -- sending, once ----------------------------------------------------------------------------


def test_with_no_env_the_run_records_not_configured_and_sends_nothing(ran, default_transport):
    assert statuses(ran) == ["not_configured"]
    assert default_transport.calls == []


def test_configured_it_sends_the_days_message_once(ran, tmp_path):
    paths, t = configured(ran, tmp_path), Recorder()
    out = send_for_day(D13, paths, transport=t)
    assert out.status is AlertStatus.SENT
    (url, data, _), = t.calls
    text = data["text"]
    assert text.splitlines()[0] == "FutEq Sentinel 2026-10-13: COMPLETED"
    assert "H1" in text and "QUIETCO" in text and "Rs 20,000.00" in text
    assert out.text == text and out.sha256 == alerts.message_sha256(text)

    again = send_for_day(D13, paths, transport=t)
    assert again.status is AlertStatus.ALREADY_SENT and len(t.calls) == 1
    assert statuses(paths).count("sent") == 1


def test_a_failed_send_is_recorded_scrubbed_and_a_later_send_succeeds(ran, tmp_path):
    paths = configured(ran, tmp_path)
    boom = Recorder(raises=ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendMessage"))
    out = send_for_day(D13, paths, transport=boom)
    assert out.status is AlertStatus.FAILED and TOKEN not in out.reason
    with open_store(paths) as store:
        last = store.alert_records(D13)[-1]
    assert last.status == "failed" and "ConnectionError" in last.reason and TOKEN not in last.reason
    assert send_for_day(D13, paths, transport=Recorder()).status is AlertStatus.SENT


def test_changed_results_for_a_day_already_sent_say_updated(ran, tmp_path):
    paths = configured(ran, tmp_path)
    with open_store(paths) as store:
        store.record_alert(D13, "0" * 64, "sent", "")          # an earlier, different message
    t = Recorder()
    assert send_for_day(D13, paths, transport=t).status is AlertStatus.SENT
    text = t.calls[0][1]["text"]
    assert text.startswith("Updated: replaces the earlier alert for 2026-10-13\n")
    assert len(text) <= 4096


def test_it_never_raises(ran, tmp_path, monkeypatch):
    paths = configured(ran, tmp_path)

    def broken(*a, **k):
        raise RuntimeError("the inputs could not be read")
    monkeypatch.setattr(alerts, "alert_inputs", broken)
    out = send_for_day(D13, paths, transport=Recorder())
    assert out.status is AlertStatus.FAILED and "RuntimeError" in out.reason


# -- the runner -------------------------------------------------------------------------------


def test_a_completed_run_sends_its_alert_after_the_outcome_is_written(tmp_path, default_transport):
    paths = configured(row7_paths(tmp_path), tmp_path)
    write_cm(paths, D13)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    (_, data, _), = default_transport.calls
    assert data["text"].startswith("FutEq Sentinel 2026-10-13: COMPLETED")
    assert statuses(paths) == ["sent"]


def test_a_refused_run_sends_its_outcome_and_reason(tmp_path, default_transport):
    paths = configured(synthetic_paths(tmp_path, with_combineoi=False), tmp_path)
    assert runner.run_day(D13, paths) is RunOutcome.REFUSED
    (_, data, _), = default_transport.calls
    assert data["text"].startswith("FutEq Sentinel 2026-10-13: REFUSED")
    assert "combineoi_13102026.zip is missing" in data["text"]


def test_a_failed_run_sends_its_alert_and_still_raises(tmp_path, default_transport, monkeypatch):
    paths = configured(row7_paths(tmp_path), tmp_path)

    def crash(*a, **k):
        raise RuntimeError("a stage crashed")
    monkeypatch.setattr(runner, "compute_day", crash)
    with pytest.raises(RuntimeError, match="a stage crashed"):
        runner.run_day(D13, paths)
    (_, data, _), = default_transport.calls
    assert data["text"].startswith("FutEq Sentinel 2026-10-13: FAILED")
    assert "a stage crashed" in data["text"]


def test_an_alert_that_breaks_never_changes_the_runs_outcome(tmp_path, monkeypatch):
    paths = configured(row7_paths(tmp_path), tmp_path)

    def broken(*a, **k):
        raise RuntimeError("the alert itself broke")
    monkeypatch.setattr(alerts, "send_for_day", broken)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED


# -- the store --------------------------------------------------------------------------------


def test_the_alert_record_is_written_outside_the_day_transaction(ran):
    with open_store(ran) as store:
        run = store.last_completed_run(D13)
        with pytest.raises(StoreError):
            with store.day_transaction(D13, run.run_id):
                store.record_alert(D13, "1" * 64, "failed", "inside")


def test_one_message_is_sent_once_per_day_at_most(ran):
    with open_store(ran) as store:
        store.record_alert(D13, "2" * 64, "sent", "")
        with pytest.raises(StoreError, match="already"):
            store.record_alert(D13, "2" * 64, "sent", "")
        store.record_alert(D13, "2" * 64, "failed", "a retry that failed is still recorded")


@pytest.mark.parametrize("status, reason", [("sent", "a reason"), ("failed", ""), ("lost", "x")])
def test_the_alert_record_refuses_a_bad_row(ran, status, reason):
    with open_store(ran) as store:
        with pytest.raises((StoreError, sqlite3.IntegrityError)):
            store.record_alert(D13, "3" * 64, status, reason)


# -- the report footer ------------------------------------------------------------------------


def test_the_footer_says_how_the_alert_went(ran, tmp_path):
    from sentinel import report
    assert "- alert: not configured (no bot token or chat id in .env)" in report.render(D13, ran)
    paths = configured(ran, tmp_path)
    send_for_day(D13, paths, transport=Recorder())
    assert "- alert: sent" in report.render(D13, paths)


# -- the CLI ----------------------------------------------------------------------------------


def test_the_cli_resends_a_day_and_prints_the_status(ran, tmp_path, capsys):
    paths = configured(ran, tmp_path)
    assert alerts.main(["alerts", "2026-10-13"], paths=paths, transport=Recorder()) == 0
    assert "SENT 2026-10-13" in capsys.readouterr().out


def test_chat_id_prints_the_chats_and_never_the_token(ran, tmp_path, capsys):
    paths = configured(ran, tmp_path)
    updates = {"ok": True, "result": [{"message": {"chat": {"id": 555, "type": "private"}}},
                                      {"message": {"chat": {"id": 555, "type": "private"}}}]}
    t = Recorder(body=json.dumps(updates))
    assert alerts.main(["alerts", "chat-id"], paths=paths, transport=t) == 0
    out = capsys.readouterr().out
    assert "555" in out and out.count("555") == 1 and TOKEN not in out
    assert t.calls[0][0] == f"https://api.telegram.org/bot{TOKEN}/getUpdates"


def test_chat_id_with_no_message_yet_says_to_press_start(ran, tmp_path, capsys):
    paths = configured(ran, tmp_path)
    t = Recorder(body=json.dumps({"ok": True, "result": []}))
    assert alerts.main(["alerts", "chat-id"], paths=paths, transport=t) == 2
    assert "Start" in capsys.readouterr().out
