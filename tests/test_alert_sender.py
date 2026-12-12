"""The alert's plumbing, without a store (#033 items 9 to 12): the settings, the .env loader, the
token scrubber, the Telegram sender through an injected transport, and the message builder.
By Claude, 19 Nov 2026, written before the code. No test here reaches the network: the sender
takes its transport as an argument, and conftest.py fails any test that opens a socket.

The token below is a made-up string in Telegram's shape, not a real token.
"""

from __future__ import annotations

import datetime as dt
import json
import socket

import pytest
import yaml

from sentinel import alerts
from sentinel.alerts import (
    Alert, AlertInputs, AlertKind, AlertSendError, AlertSettings, TelegramConfig, build_message,
    load_alert_settings, load_telegram, message_sha256, scrub, send_telegram,
)
from sentinel.monitor_config import DEFAULT_MONITOR_CONFIG_PATH, MonitorConfigError
from sentinel.monitor_types import Finding, Level, Monitor
from sentinel.store import Refusal, RefusalStage, RunOutcome

TOKEN = "123456789:AAFakeTokenForTestsOnly_xyzXYZ0123456789"
CHAT = "987654321"
CFG = TelegramConfig(TOKEN, CHAT)
D = dt.date(2026, 10, 13)
TIMEOUT = (5, 10)


class Recorder:
    """A transport that records each call and answers as told."""

    def __init__(self, status=200, body='{"ok": true, "result": {}}', raises=None):
        self.calls, self.status, self.body, self.raises = [], status, body, raises

    def __call__(self, url, data, timeout):
        self.calls.append((url, dict(data), timeout))
        if self.raises is not None:
            raise self.raises
        return self.status, self.body


# -- the network guard ------------------------------------------------------------------------


def test_the_guard_refuses_a_real_connection(network_attempts):
    with pytest.raises(OSError, match="network"):
        socket.create_connection(("api.telegram.org", 443), timeout=1)
    assert network_attempts                       # recorded, so a swallowed attempt still fails
    network_attempts.clear()                      # this one was on purpose


# -- the settings -----------------------------------------------------------------------------


def test_the_alert_settings_come_from_monitors_yaml():
    assert load_alert_settings(DEFAULT_MONITOR_CONFIG_PATH) == AlertSettings(5, 10, 4096)


def _settings_with(tmp_path, key, value):
    raw = yaml.safe_load(DEFAULT_MONITOR_CONFIG_PATH.read_text(encoding="utf-8"))
    raw["alerts"][key]["value"] = value
    path = tmp_path / "monitors.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("key, value", [("connect_timeout_s", 0), ("read_timeout_s", 0),
                                        ("max_message_chars", 4097), ("max_message_chars", 199)])
def test_settings_outside_their_range_are_refused(tmp_path, key, value):
    with pytest.raises(MonitorConfigError):
        load_alert_settings(_settings_with(tmp_path, key, value))


# -- the .env loader --------------------------------------------------------------------------


def test_a_complete_env_file_gives_the_config(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT}\n", encoding="utf-8")
    assert load_telegram(env) == CFG


@pytest.mark.parametrize("text", ["", "TELEGRAM_BOT_TOKEN=\nTELEGRAM_CHAT_ID=\n",
                                  f"TELEGRAM_BOT_TOKEN={TOKEN}\n", f"TELEGRAM_CHAT_ID={CHAT}\n",
                                  f"TELEGRAM_BOT_TOKEN=  \nTELEGRAM_CHAT_ID={CHAT}\n"])
def test_a_missing_or_blank_value_is_not_configured(tmp_path, text):
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    assert load_telegram(env) is None


def test_no_env_file_or_none_is_not_configured(tmp_path):
    assert load_telegram(tmp_path / "missing.env") is None
    assert load_telegram(None) is None


def test_the_environment_is_never_read(tmp_path, monkeypatch):
    """#033 item 10: .env only, through dotenv_values, so a stray variable cannot configure it."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    assert load_telegram(tmp_path / "missing.env") is None


def test_the_config_never_shows_its_token():
    assert TOKEN not in repr(CFG) and TOKEN not in str(CFG)
    assert CHAT in repr(CFG)


# -- the scrubber -----------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    f"ConnectionError: https://api.telegram.org/bot{TOKEN}/sendMessage timed out",
    f"bot{TOKEN.replace(':', '%3A')}/sendMessage",           # as a URL may encode it
    f"{TOKEN} {TOKEN}",
])
def test_the_token_is_scrubbed_however_it_appears(text):
    out = scrub(text, TOKEN)
    assert TOKEN not in out and TOKEN.replace(":", "%3A") not in out
    assert "<token>" in out
    assert TOKEN.split(":")[1] not in out                      # nor its secret half alone


def test_scrubbing_an_empty_token_changes_nothing():
    assert scrub("nothing secret", "") == "nothing secret"


# -- the sender -------------------------------------------------------------------------------


def test_a_message_is_posted_to_the_bot_with_the_chat_and_the_timeouts():
    t = Recorder()
    send_telegram("hello", CFG, transport=t, timeout=TIMEOUT)
    (url, data, timeout), = t.calls
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert data == {"chat_id": CHAT, "text": "hello"}            # plain text: no parse_mode
    assert timeout == TIMEOUT


@pytest.mark.parametrize("transport, words", [
    (Recorder(raises=ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendMessage: refused")),
     "ConnectionError"),
    (Recorder(raises=TimeoutError("read timed out")), "TimeoutError"),
    (Recorder(status=401, body='{"ok": false, "description": "Unauthorized"}'), "401"),
    (Recorder(status=200, body='{"ok": false, "description": "Bad Request: chat not found"}'),
     "chat not found"),
    (Recorder(status=200, body="<html>not json</html>"), "not JSON"),
])
def test_every_failure_raises_one_error_with_the_token_scrubbed(transport, words):
    with pytest.raises(AlertSendError) as err:
        send_telegram("hello", CFG, transport=transport, timeout=TIMEOUT)
    assert words in str(err.value)
    assert TOKEN not in str(err.value) and TOKEN.split(":")[1] not in str(err.value)
    assert err.value.__cause__ is None and err.value.__suppress_context__  # no traceback carries it


# -- the message ------------------------------------------------------------------------------


def ins(**over):
    base = dict(day=D, outcome=RunOutcome.COMPLETED)
    base.update(over)
    return AlertInputs(**base)


def test_a_quiet_day_says_nothing_to_alert():
    """#033 C: every run sends, so silence never reads as all clear."""
    text = build_message(ins(), (), 4096)
    assert text.splitlines()[0] == "FutEq Sentinel 2026-10-13: COMPLETED"
    assert "Nothing to alert." in text
    assert text.splitlines()[-1] == "Report: reports/2026-10-13.md"


def test_the_lines_come_in_order_after_the_counts():
    lines = (Alert(AlertKind.ROW7_BREACH, "C1 over client_nri"), Alert(AlertKind.ROW6_BREACH, "ban"))
    notice = Finding(Monitor.FUTEQ_JUMP, Level.NOTICE, "INE000A01010", "ALPHA", "n")
    per_stock = (Refusal(D, RefusalStage.PENALTY, "INE000A01010", "no close"),
                 Refusal(D, RefusalStage.ROW7, "INE000B01010", "no MWPL"),
                 Refusal(D, RefusalStage.ROW7, "INE000C01010", "no MWPL"))
    text = build_message(ins(findings=(notice,), per_stock_refusals=per_stock), lines, 4096)
    rows = text.splitlines()
    assert rows[1] == "2 alert line(s); 1 NOTICE(s); 3 per-stock refusal(s) (penalty 1, row7 2)"
    assert rows[2:4] == ["- C1 over client_nri", "- ban"]
    assert "Nothing to alert." not in text


def test_a_run_that_did_not_complete_has_no_counts_line():
    text = build_message(ins(outcome=RunOutcome.REFUSED, reason="x"),
                         (Alert(AlertKind.RUN, "run REFUSED for 2026-10-13: x"),), 4096)
    assert text.splitlines()[0] == "FutEq Sentinel 2026-10-13: REFUSED"
    assert text.splitlines()[1] == "- run REFUSED for 2026-10-13: x"


def test_a_long_message_is_cut_on_a_line_and_says_how_many_more():
    lines = tuple(Alert(AlertKind.ROW6_BREACH, f"breach number {i:03d} " + "x" * 50) for i in range(200))
    text = build_message(ins(), lines, 1000)
    assert len(text) <= 1000
    rows = text.splitlines()
    shown = [r for r in rows if r.startswith("- ")]
    assert rows[-1] == f"... {200 - len(shown)} more line(s) not shown; see the report: reports/2026-10-13.md"
    assert all(r.startswith("- breach number") and r.endswith("x" * 50) for r in shown)  # whole lines


def test_one_line_longer_than_the_limit_is_cut_with_an_ellipsis():
    text = build_message(ins(), (Alert(AlertKind.ROW6_BREACH, "y" * 5000),), 300)
    assert len(text) <= 300 and "more line(s) not shown" in text


def test_the_message_and_its_hash_depend_only_on_the_inputs():
    lines = (Alert(AlertKind.ROW6_BREACH, "ban"),)
    one, two = build_message(ins(), lines, 4096), build_message(ins(), lines, 4096)
    assert one == two and message_sha256(one) == message_sha256(two)
    assert len(message_sha256(one)) == 64
    assert message_sha256(one) != message_sha256(build_message(ins(), (), 4096))
