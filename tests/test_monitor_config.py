"""`config/monitors.yaml` and its loader (DECISIONS.md #029 item 1).

The monitors' thresholds are project choices, not circulars, so they live outside `rules.yaml`
and its verified/unverified machinery. What they must carry instead is the decision that set
them and the measurement behind it. The loader is strict for the same reason the rules loader
is: a misspelt key, a flipped operator or a float where an exact ratio belongs would still run,
and the monitor would quietly check the wrong thing.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from fractions import Fraction

import pytest
import yaml

from sentinel.monitor_config import (
    DEFAULT_MONITOR_CONFIG_PATH,
    MonitorConfigError,
    load_monitor_config,
)
from sentinel.rules import load_rules


@pytest.fixture
def raw():
    return yaml.safe_load(DEFAULT_MONITOR_CONFIG_PATH.read_text(encoding="utf-8"))


def write(tmp_path, data):
    p = tmp_path / "monitors.yaml"
    p.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return p


# ------------------------------------------------------------------ the real file


def test_the_real_file_loads():
    cfg = load_monitor_config()
    assert len(cfg) == 18        # #029's 13, #031's two, and #033's three alert settings


@pytest.mark.parametrize("path, value", [
    ("futeq_jump.normal_pts", Decimal("12")),
    ("futeq_jump.expiry_pts", Decimal("21")),
    ("split.min_mwpl_ratio", Decimal("1.9")),
    ("split.oi_ratio_tolerance", Decimal("0.25")),
    ("spike_revert.move_back_pts", Decimal("4.5")),
    ("row_count.notice_drop_rows", 4),
    ("row_count.refuse_drop_rows", 10),
    ("reset_mwpl.band_low", Fraction(2, 3)),
    ("reset_mwpl.band_high", Fraction(3, 2)),
    ("reset_mwpl.rounding_shares", 1),
    ("mwpl_other_days.alert_stocks", 3),
    ("fo_list.expiry_vanish_alert_stocks", 4),
    ("fo_list.zero_sessions_before_exit", 2),
])
def test_each_value_is_the_one_029_decided(path, value):
    got = load_monitor_config().value(path)
    assert got == value
    assert type(got) is type(value)


@pytest.mark.parametrize("path, item", [
    ("futeq_jump.normal_pts", 2), ("split.min_mwpl_ratio", 2), ("spike_revert.move_back_pts", 3),
    ("row_count.refuse_drop_rows", 4), ("reset_mwpl.band_low", 5),
    ("mwpl_other_days.alert_stocks", 6), ("fo_list.expiry_vanish_alert_stocks", 7),
])
def test_each_threshold_cites_its_029_item(path, item):
    assert load_monitor_config().get(path).decision.startswith(f"#029 item {item}")


def test_every_threshold_carries_evidence():
    cfg = load_monitor_config()
    for path in cfg:
        assert cfg.get(path).evidence.strip(), path


def test_the_band_is_exact_fractions_not_rounded_decimals():
    # #029 item 5: written as x0.6667 the band fired 8 times in four resets, on stocks capped
    # at exactly 2/3; as an exact 2/3 it fires 3 times.
    cfg = load_monitor_config()
    assert cfg.value("reset_mwpl.band_low") == Fraction(2, 3)
    assert cfg.value("reset_mwpl.band_low") != Fraction("0.6667")


def test_no_monitor_threshold_sits_in_rules_yaml():
    # #029 item 1: rules.yaml stays regulation only.
    rules = load_rules(warn=False)
    assert not [p for p in rules if p.split(".")[0] in
                {"futeq_jump", "split", "spike_revert", "row_count", "reset_mwpl",
                 "mwpl_other_days", "fo_list", "monitors"}]


# ------------------------------------------------------------------ compare()


def test_compare_applies_the_operator_strictly():
    cfg = load_monitor_config()
    assert not cfg.compare("futeq_jump.normal_pts", Decimal("12"))
    assert cfg.compare("futeq_jump.normal_pts", Decimal("12.0001"))
    assert not cfg.compare("row_count.notice_drop_rows", 4)
    assert cfg.compare("row_count.notice_drop_rows", 5)
    assert cfg.compare("split.min_mwpl_ratio", Decimal("1.9"))
    assert cfg.compare("mwpl_other_days.alert_stocks", 3)
    assert not cfg.compare("mwpl_other_days.alert_stocks", 2)


def test_compare_refuses_a_float_observation():
    # A float utilisation point is already inexact; the monitors work in Decimal.
    with pytest.raises(TypeError):
        load_monitor_config().compare("futeq_jump.normal_pts", 12.5)


def test_a_threshold_with_no_operator_cannot_be_compared():
    with pytest.raises(MonitorConfigError, match="no operator"):
        load_monitor_config().compare("reset_mwpl.rounding_shares", 1)


def test_an_unknown_path_is_a_key_error():
    with pytest.raises(KeyError):
        load_monitor_config().get("futeq_jump.normal_points")


# ------------------------------------------------------------------ refusals


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(MonitorConfigError, match="no monitor config"):
        load_monitor_config(tmp_path / "absent.yaml")


def test_a_missing_threshold_is_refused(tmp_path, raw):
    del raw["row_count"]["refuse_drop_rows"]
    with pytest.raises(MonitorConfigError, match="row_count.refuse_drop_rows"):
        load_monitor_config(write(tmp_path, raw))


def test_a_misspelt_threshold_is_refused(tmp_path, raw):
    raw["row_count"]["refuse_drop_row"] = raw["row_count"].pop("refuse_drop_rows")
    with pytest.raises(MonitorConfigError, match="refuse_drop_row"):
        load_monitor_config(write(tmp_path, raw))


def test_an_unknown_section_is_refused(tmp_path, raw):
    raw["lot_size"] = {}
    with pytest.raises(MonitorConfigError, match="lot_size"):
        load_monitor_config(write(tmp_path, raw))


def test_a_misspelt_key_inside_a_threshold_is_refused(tmp_path, raw):
    raw["futeq_jump"]["normal_pts"]["operatr"] = raw["futeq_jump"]["normal_pts"].pop("operator")
    with pytest.raises(MonitorConfigError, match="operatr"):
        load_monitor_config(write(tmp_path, raw))


@pytest.mark.parametrize("key", ["value", "operator", "unit", "decision", "evidence"])
def test_each_required_key_is_required(tmp_path, raw, key):
    del raw["futeq_jump"]["normal_pts"][key]
    with pytest.raises(MonitorConfigError, match=key):
        load_monitor_config(write(tmp_path, raw))


def test_a_flipped_operator_is_refused(tmp_path, raw):
    # ">=" at 12 would alert on exactly 12; #029 item 2 says "above 12".
    raw["futeq_jump"]["normal_pts"]["operator"] = ">="
    with pytest.raises(MonitorConfigError, match="operator"):
        load_monitor_config(write(tmp_path, raw))


def test_a_wrong_unit_is_refused(tmp_path, raw):
    raw["row_count"]["notice_drop_rows"]["unit"] = "percent"
    with pytest.raises(MonitorConfigError, match="unit"):
        load_monitor_config(write(tmp_path, raw))


def test_a_decision_citing_the_wrong_item_is_refused(tmp_path, raw):
    raw["spike_revert"]["move_back_pts"]["decision"] = "#029 item 2"
    with pytest.raises(MonitorConfigError, match="#029 item 3"):
        load_monitor_config(write(tmp_path, raw))


def test_blank_evidence_is_refused(tmp_path, raw):
    raw["futeq_jump"]["normal_pts"]["evidence"] = "  "
    with pytest.raises(MonitorConfigError, match="evidence"):
        load_monitor_config(write(tmp_path, raw))


def test_a_float_for_a_whole_count_is_refused(tmp_path, raw):
    raw["row_count"]["notice_drop_rows"]["value"] = 4.0
    with pytest.raises(MonitorConfigError, match="whole number"):
        load_monitor_config(write(tmp_path, raw))


def test_a_boolean_is_not_a_count(tmp_path, raw):
    raw["reset_mwpl"]["rounding_shares"]["value"] = True
    with pytest.raises(MonitorConfigError, match="whole number"):
        load_monitor_config(write(tmp_path, raw))


def test_a_float_for_the_band_is_refused(tmp_path, raw):
    raw["reset_mwpl"]["band_low"]["value"] = 0.6667
    with pytest.raises(MonitorConfigError, match="exact"):
        load_monitor_config(write(tmp_path, raw))


def test_a_decimal_threshold_written_as_a_string_is_accepted(tmp_path, raw):
    raw["spike_revert"]["move_back_pts"]["value"] = "4.5"
    cfg = load_monitor_config(write(tmp_path, raw))
    assert cfg.value("spike_revert.move_back_pts") == Decimal("4.5")


def test_a_non_number_is_refused(tmp_path, raw):
    raw["spike_revert"]["move_back_pts"]["value"] = "four and a half"
    with pytest.raises(MonitorConfigError, match="number"):
        load_monitor_config(write(tmp_path, raw))


# ------------------------------------------------------------------ the thresholds agree


def test_refusing_needs_a_bigger_drop_than_a_notice(tmp_path, raw):
    raw["row_count"]["refuse_drop_rows"]["value"] = 4
    with pytest.raises(MonitorConfigError, match="refuse_drop_rows"):
        load_monitor_config(write(tmp_path, raw))


def test_the_band_must_straddle_one(tmp_path, raw):
    raw["reset_mwpl"]["band_low"]["value"] = "3/2"
    with pytest.raises(MonitorConfigError, match="band"):
        load_monitor_config(write(tmp_path, raw))


def test_the_split_ratio_must_sit_above_the_reset_band(tmp_path, raw):
    # #029 item 2: the split rule cannot catch a reset stock only because x1.9 is above the
    # band's x1.5. A split ratio inside the band would exempt reset stocks from items 2 and 5.
    raw["split"]["min_mwpl_ratio"]["value"] = 1.4
    with pytest.raises(MonitorConfigError, match="min_mwpl_ratio"):
        load_monitor_config(write(tmp_path, raw))


def test_the_expiry_threshold_must_not_be_below_the_normal_one(tmp_path, raw):
    raw["futeq_jump"]["expiry_pts"]["value"] = 10
    with pytest.raises(MonitorConfigError, match="expiry_pts"):
        load_monitor_config(write(tmp_path, raw))


@pytest.mark.parametrize("bad", [0, 1, "1.5"])
def test_the_split_tolerance_is_a_fraction_between_0_and_1(tmp_path, raw, bad):
    raw["split"]["oi_ratio_tolerance"]["value"] = bad
    with pytest.raises(MonitorConfigError, match="oi_ratio_tolerance"):
        load_monitor_config(write(tmp_path, raw))


# ------------------------------------------------------------------ the circular watcher (#031)
# Written by Claude on 18 Nov 2026, before the loader change.


def test_the_circulars_section_holds_031s_two_settings():
    cfg = load_monitor_config()
    assert cfg.value("circulars.warn_after_sessions") == 1
    assert type(cfg.value("circulars.warn_after_sessions")) is int
    assert cfg.get("circulars.warn_after_sessions").operator == ">="
    assert cfg.get("circulars.tracked_from").operator is None


@pytest.mark.parametrize("path", ["circulars.warn_after_sessions", "circulars.tracked_from"])
def test_the_circulars_settings_cite_031_item_5(path):
    assert load_monitor_config().get(path).decision.startswith("#031 item 5")


def test_tracked_from_is_none_until_set_by_hand():
    # Set to the session the first check covers, by hand (#031 addendum); null before.
    value = load_monitor_config().value("circulars.tracked_from")
    assert value is None or type(value) is dt.date


def test_tracked_from_takes_a_date(tmp_path, raw):
    raw["circulars"]["tracked_from"]["value"] = dt.date(2026, 11, 18)
    assert load_monitor_config(write(tmp_path, raw)).value("circulars.tracked_from") == dt.date(2026, 11, 18)


@pytest.mark.parametrize("bad", ["2026-11-18", dt.datetime(2026, 11, 18, 19, 30), 20261118, True])
def test_tracked_from_refuses_anything_but_a_date_or_null(tmp_path, raw, bad):
    # A quoted date is a string, not a date: the same trap as rules.yaml's `verified`.
    raw["circulars"]["tracked_from"]["value"] = bad
    with pytest.raises(MonitorConfigError, match="date"):
        load_monitor_config(write(tmp_path, raw))


@pytest.mark.parametrize("bad", [0, -1])
def test_warn_after_must_be_at_least_one(tmp_path, raw, bad):
    raw["circulars"]["warn_after_sessions"]["value"] = bad
    with pytest.raises(MonitorConfigError, match="at least 1"):
        load_monitor_config(write(tmp_path, raw))


def test_a_circulars_setting_citing_029_is_refused(tmp_path, raw):
    raw["circulars"]["warn_after_sessions"]["decision"] = "#029 item 5"
    with pytest.raises(MonitorConfigError, match="#031 item 5"):
        load_monitor_config(write(tmp_path, raw))


def test_compare_on_tracked_from_is_refused():
    with pytest.raises(MonitorConfigError, match="no operator"):
        load_monitor_config().compare("circulars.tracked_from", 1)
