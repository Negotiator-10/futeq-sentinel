"""Tests for the rules loader.

Two halves. The first checks the real `config/rules.yaml` and the numbers in it, so that a
typo in a threshold fails a test rather than quietly changing what the engine enforces. The
second feeds the loader deliberately broken configs, one per failure mode, because a validator
that has never been shown a bad file is not known to validate anything.

Every broken config below is a mistake that was actually made in `config/rules.yaml` on
2 Nov 2026, or one that the same hand would make next.
"""

from __future__ import annotations

import datetime as dt
import textwrap
import warnings

import pytest

from sentinel.rules import (
    DEFAULT_CONFIG_PATH,
    RuleConfigError,
    Threshold,
    UnverifiedRuleError,
    load_rules,
)


@pytest.fixture(scope="module")
def rules():
    """The real config. `warn=False` because the assumed-threshold warning has its own test."""
    return load_rules(warn=False)


def write_config(tmp_path, body: str):
    path = tmp_path / "rules.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# The real config
# ---------------------------------------------------------------------------


def test_the_real_config_loads(rules):
    assert len(rules) > 30
    assert DEFAULT_CONFIG_PATH.is_file()


def test_every_threshold_has_provenance(rules):
    """The point of the whole module. No threshold without a source."""
    for path in rules:
        threshold = rules.describe(path)
        assert threshold.source.strip(), path
        assert threshold.verified is not None or threshold.assumed or path in rules.unverified


def test_ban_entry_is_strictly_greater(rules):
    """SPEC.md row 4. "Exceeds 95%", so exactly 95% is not a ban."""
    entry = rules.get("single_stock.ban.entry_utilisation")
    assert entry.value == 0.95
    assert entry.operator == ">"

    assert entry.compare(0.96) is True
    assert entry.compare(0.95) is False
    assert entry.compare(0.94) is False


def test_ban_exit_is_inclusive(rules):
    """SPEC.md row 5. "80% or below", so exactly 80% is a release.

    Together with the test above, this is the one thing in the config that is most likely to be
    implemented backwards, and the one thing the `operator` field exists to prevent.
    """
    exit_ = rules.get("single_stock.ban.exit_utilisation")
    assert exit_.value == 0.80
    assert exit_.operator == "<="

    assert exit_.compare(0.80) is True
    assert exit_.compare(0.7999) is True
    assert exit_.compare(0.8001) is False


def test_the_two_boundaries_are_inclusive_in_opposite_directions(rules):
    """The asymmetry itself, stated as one assertion.

    A scrip exactly on its entry threshold is not banned; a scrip exactly on its exit threshold
    is released. Both edges favour the trader, and they do so by different wording in two
    different circulars.
    """
    assert rules.compare("single_stock.ban.entry_utilisation", 0.95) is False
    assert rules.compare("single_stock.ban.exit_utilisation", 0.80) is True


def test_minutes_in_year_is_the_denominator(rules):
    """The error that would not have crashed.

    8,670 is the minutes-to-expiry in NSE's worked example - the numerator of T. Putting it here
    makes T come out at 1.0 instead of 0.0165, which corrupts every option delta by about sixty
    times without raising anything.
    """
    minutes = rules.value("mechanics.delta.minutes_in_year")
    assert minutes == 525_600
    assert minutes == 365 * 24 * 60

    # NSE's published worked example: 15:00:05 on 24 Sep 2025, expiry 30 Sep 2025.
    assert round(8_670 / minutes, 4) == 0.0165


def test_index_futures_floor_is_500_crore(rules):
    """SPEC.md row 13. The floor binds below Rs 3,333 cr of index futures OI."""
    floor = rules.value("index.futures.floor_cr")
    share = rules.value("index.futures.fpi_cat_1_mf_tm_prop_client_share")
    assert floor == 500
    assert share == 0.15

    # At 2,000 cr of OI, 15% is 300 cr, so the limit is the floor and not the percentage.
    assert max(0.15 * 2_000, floor) == 500


def test_index_futures_declares_no_operator(rules):
    """"Higher of X or Y" is a MAX, not a comparison. Asking it to compare is an error."""
    threshold = rules.get("index.futures.fpi_cat_1_mf_tm_prop_client_share")
    assert threshold.operator is None
    with pytest.raises(RuleConfigError, match="no operator declared"):
        threshold.compare(0.20)


def test_entity_limits_are_seven_distinct_categories(rules):
    """SPEC.md row 7. Collapsing FPI Cat II to one number is the likely bug."""
    assert rules.value("single_stock.entity_limits.fpi_cat_2_other") == 0.20
    assert rules.value("single_stock.entity_limits.fpi_cat_2_individual_family_corporate") == 0.10

    # The same position, 15% of MWPL, breaches for one sub-category and not the other.
    assert rules.compare("single_stock.entity_limits.fpi_cat_2_individual_family_corporate", 0.15)
    assert not rules.compare("single_stock.entity_limits.fpi_cat_2_other", 0.15)


def test_eod_and_intraday_index_option_limits_are_separate(rules):
    """SPEC.md rows 8 and 9. The gross limits coincide; the net limits do not."""
    assert rules.value("index.options_eod.net_futeq_oi_cr") == 1_500
    assert rules.value("index.options_intraday.net_futeq_oi_cr") == 5_000
    assert rules.value("index.options_eod.gross_futeq_oi_cr") == 10_000
    assert rules.value("index.options_intraday.gross_futeq_oi_cr") == 10_000


def test_rupee_figures_are_numbers_not_strings(rules):
    """`1,500` with a comma parses as the string '1,500' and silently breaks all arithmetic."""
    for path in rules:
        if path.endswith("_cr"):
            assert isinstance(rules.describe(path).value, (int, float)), path


def test_the_closing_window_has_two_ends(rules):
    """An unquoted 15:30 is the integer 930 in YAML. A window also needs a start."""
    window = rules.value("index.options_intraday.closing_snapshot_window")
    assert window == ["14:45", "15:30"]
    assert all(isinstance(end, str) for end in window)


def test_passive_increases_are_not_breaches(rules):
    """SPEC.md rows 6 and 14. Same arithmetic, two causes, opposite answers."""
    assert rules.value("single_stock.ban.passive_increase_is_breach") is False
    assert rules.value("single_stock.ban.active_increase_is_breach") is True
    assert rules.value("index.passive_breach.oi_drop_is_violation") is False
    assert rules.value("index.passive_breach.measured_against_previous_day_oi") is True


def test_sign_change_is_not_an_acceptable_reduction(rules):
    """+10 to 0 is permitted; +10 to -5 is not, although the magnitude fell."""
    assert rules.value("single_stock.ban.sign_change_allowed") is False


def test_no_cure_period_at_the_close(rules):
    """SPEC.md row 10."""
    assert rules.value("mechanics.cure_period.minutes") == 15
    assert rules.value("mechanics.cure_period.applies_to_closing_snapshot") is False


def test_verified_dates_are_dates(rules):
    for path in rules:
        verified = rules.describe(path).verified
        assert verified is None or isinstance(verified, dt.date), path


# ---------------------------------------------------------------------------
# Unverified and assumed thresholds
# ---------------------------------------------------------------------------


def test_the_one_unverified_rule_refuses_to_be_evaluated(rules):
    """The single-stock delta convention left this list on 13 Nov 2026: SURV71090 Annexure 2.
    The ban-period penalty rate left it on 19 Nov 2026 as an assumption from NSE Clearing FAQ 11
    (#033 A)."""
    assert set(rules.unverified) == {"single_stock.intraday_mwpl.asm_trigger"}
    for path in rules.unverified:
        with pytest.raises(UnverifiedRuleError):
            rules.get(path)
        with pytest.raises(UnverifiedRuleError):
            rules.value(path)


def test_an_unverified_rule_can_still_be_described(rules):
    """Reports need to say "unknown, and here is why" without being able to evaluate it."""
    threshold = rules.describe("single_stock.intraday_mwpl.asm_trigger")
    assert threshold.value is None
    assert "5.4.1.1" in threshold.source


def test_the_ban_period_rate_is_verified_from_ncl_70085(rules):
    """Verified 7 Dec 2026 against NCL/CMPT/70085 Annexure 1 para 2.5 (in force from 6 Dec 2025 by
    NCL/CMPT/71501); until then FAQ 11 only, so assumed (#033 A). The structure keys keep the
    Master Circular."""
    threshold = rules.get("single_stock.ban.penalty_rate")
    assert threshold.value == 0.01
    assert threshold.verified == dt.date(2026, 12, 7) and not threshold.assumed
    assert threshold.source.startswith("NCL/CMPT/70085")
    assert "para 2.5" in threshold.source and "NCL/CMPT/71501" in threshold.source
    assert rules.get("single_stock.ban.penalty_base").value == "increase"


PENALTY_FIGURES = {
    "single_stock.entity_limits_penalty.rate": 0.01,
    "single_stock.entity_limits_penalty.cap_rupees": 100_000,
    "single_stock.entity_limits_penalty.floor_rupees": 5_000,
    "single_stock.entity_limits_penalty.price_basis": "cm_normal_market_close",
    "single_stock.entity_limits_penalty.charged_per": "entity_stock_day",
}


@pytest.mark.parametrize("path, value", PENALTY_FIGURES.items())
def test_the_entity_limit_penalty_figures_are_verified_from_ncl_70271(rules, path, value):
    """Verified 7 Dec 2026 against NCL/CMPT/70271 Section B; until then they rested on NSE
    Clearing FAQ 16 only, so they were assumed (#033 item 2)."""
    threshold = rules.get(path)
    assert threshold.value == value and type(threshold.value) is type(value)
    assert threshold.verified == dt.date(2026, 12, 7) and not threshold.assumed
    assert threshold.source.startswith("NCL/CMPT/70271")
    assert "Section B" in threshold.source


def test_the_contract_delta_files_vol_day_is_observed_not_cited(rules):
    """Found 16 Nov 2026 by the delta harness (DECISIONS.md #024): NSE's end-of-day file uses
    its own trade date's vol, where the SOPs' intraday snapshots use T-1's. An observation, with
    the files it rests on named, and the SOP rows left as they are."""
    threshold = rules.get("mechanics.delta.contract_delta_file_vol_day")
    assert threshold.value == "trade_date"
    assert threshold.verified == dt.date(2026, 11, 16)
    assert "mechanics.delta.contract_delta_file_vol_day" not in rules.assumed
    assert threshold.source.startswith("observed (not a circular)")
    for f in ("Contract_Delta_30102026.csv", "FOVOLT_30102026.csv", "Contract_Delta_03112026.csv",
              "FOVOLT_03112026.csv", "FOVOLT_29102026.csv", "FOVOLT_02112026.csv"):
        assert f in threshold.source
    assert rules.value("mechanics.delta.volatility_basis_index").startswith("t_minus_1_")
    assert rules.value("mechanics.delta.volatility_basis_stock").startswith("t_minus_1_")


def test_the_contract_delta_files_vol_column_is_observed_per_group(rules):
    """#024 items 10, 12 and 13: NSE's end-of-day file uses FOVOLT column N for indices and for
    stocks. An observation, with the files it rests on named; the SOP rows stay the circulars'
    reading, and the stock row says that SURV71090 paras 2.2 and 2.8 disagree."""
    threshold = rules.get("mechanics.delta.contract_delta_file_vol_column")
    assert threshold.value == {"index": "N", "stock": "N"}
    assert threshold.verified == dt.date(2026, 11, 16)
    assert "mechanics.delta.contract_delta_file_vol_column" not in rules.assumed
    assert threshold.source.startswith("observed (not a circular)")
    for f in ("Contract_Delta_30102026.csv", "FOVOLT_30102026.csv", "Contract_Delta_03112026.csv",
              "FOVOLT_03112026.csv", "BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip",
              "BhavCopy_NSE_FO_0_0_0_20261103_F_0000.csv.zip"):
        assert f in threshold.source
    for count in ("7,689", "7,795", "12,189", "11,841"):
        assert count in threshold.source
    assert "end-of-day" in threshold.note
    stock = rules.describe("mechanics.delta.volatility_basis_stock")
    assert stock.value == "t_minus_1_eod_underlying_annualised"
    assert "disagree" in stock.note and "2.2" in stock.note and "2.8" in stock.note
    assert "contract_delta_file_vol_column" in stock.note


def test_the_reset_calendar_is_observed_not_assumed(rules):
    """An assumption until 11 Nov 2026; then seen in all four quarters by the year's replay. It
    is sourced as an observation, the way the calendar's Muhurat verdicts are, not as a citation."""
    assert "single_stock.mwpl.reset_calendar" not in rules.assumed
    threshold = rules.describe("single_stock.mwpl.reset_calendar")
    assert threshold.verified == dt.date(2026, 11, 11)
    assert threshold.value == [1, 4, 7, 10]
    assert threshold.source.startswith("observed (not a circular)")
    for f in ("combineoi_31122025.zip", "combineoi_01012026.zip", "combineoi_30032026.zip",
              "combineoi_01042026.zip", "combineoi_30062026.zip", "combineoi_01072026.zip",
              "combineoi_30092026.zip", "combineoi_01102026.zip"):
        assert f in threshold.source


def test_the_real_config_has_exactly_these_assumptions():
    """The stock expiry-day end time, 15:40: SURV75524 sets it for index derivatives only, and it
    reaches stocks only through SURV71090's reference to SURV70553 (DECISIONS.md #024). The ban-
    period rate and the five entity-limit penalty keys left this list on 7 Dec 2026, verified
    against NCL/CMPT/70085 and 70271. Any other assumption appearing here is new and needs a
    decision of its own."""
    with pytest.warns(UserWarning, match="mechanics.delta.expiry_day_end_time_stock") as caught:
        rules = load_rules()
    assert len(caught) == 1
    assert rules.assumed == ("mechanics.delta.expiry_day_end_time_stock",)
    threshold = rules.describe("mechanics.delta.expiry_day_end_time_stock")
    assert threshold.value == "15:40"
    assert threshold.verified is None


def test_the_delta_rules_split_by_underlying(rules):
    """Index and stock deltas differ in vol (SURV70553 vs SURV71090) and, for now, in how sure we
    are of the expiry-day end time. The old unsplit keys must not come back."""
    assert rules.value("mechanics.delta.volatility_basis_index") == (
        "t_minus_1_eod_higher_of_underlying_and_futures_annualised")
    assert rules.value("mechanics.delta.volatility_basis_stock") == (
        "t_minus_1_eod_underlying_annualised")
    assert rules.describe("mechanics.delta.volatility_basis_stock").verified == dt.date(2026, 11, 13)
    assert rules.value("mechanics.delta.expiry_day_end_time_index") == "15:40"
    assert rules.describe("mechanics.delta.expiry_day_end_time_index").verified == dt.date(2026, 11, 13)
    for gone in ("mechanics.delta.volatility_basis", "mechanics.delta.expiry_day_end_time"):
        with pytest.raises(KeyError):
            rules.describe(gone)


def test_loading_warns_about_assumed_thresholds(tmp_path):
    """An assumption must announce itself at least once per run. The real config has none left,
    so the warning is tested on one built for it."""
    path = write_config(
        tmp_path,
        """
        single_stock:
          made_up:
            threshold:
              value: 3
              source: "ASSUMPTION - a test of the warning"
              verified: null
        """,
    )
    with pytest.warns(UserWarning, match="rest on an assumption"):
        rules = load_rules(path)
    assert rules.assumed == ("single_stock.made_up.threshold",)


# ---------------------------------------------------------------------------
# What the loader refuses
# ---------------------------------------------------------------------------


def test_a_bare_value_is_refused(tmp_path):
    """The entity_limits mistake: seven reasonable-looking numbers and no provenance at all."""
    path = write_config(
        tmp_path,
        """
        single_stock:
          entity_limits:
            client_nri: 0.10
        """,
    )
    with pytest.raises(RuleConfigError, match="expected a mapping"):
        load_rules(path, warn=False)


def test_a_missing_source_is_refused(tmp_path):
    path = write_config(
        tmp_path,
        """
        single_stock:
          ban:
            entry_utilisation:
              value: 0.95
              verified: 2026-11-02
        """,
    )
    with pytest.raises(RuleConfigError, match="missing source"):
        load_rules(path, warn=False)


def test_a_missing_verified_is_refused(tmp_path):
    path = write_config(
        tmp_path,
        """
        single_stock:
          ban:
            entry_utilisation:
              value: 0.95
              source: "SEBI 2025/79 para 5.2.6"
        """,
    )
    with pytest.raises(RuleConfigError, match="missing verified"):
        load_rules(path, warn=False)


def test_a_null_verified_with_no_excuse_is_refused(tmp_path):
    """The honest states are a date, an ASSUMPTION, or a listing. Blank is not one of them."""
    path = write_config(
        tmp_path,
        """
        single_stock:
          ban:
            entry_utilisation:
              value: 0.95
              source: "SEBI 2025/79 para 5.2.6"
              verified: null
        """,
    )
    with pytest.raises(RuleConfigError, match="neither an"):
        load_rules(path, warn=False)


def test_a_misspelled_key_is_refused(tmp_path):
    """`operatro` would be ignored by a plain YAML load, leaving the comparison undeclared."""
    path = write_config(
        tmp_path,
        """
        single_stock:
          ban:
            entry_utilisation:
              value: 0.95
              operatro: ">"
              source: "SEBI 2025/79 para 5.2.6"
              verified: 2026-11-02
        """,
    )
    with pytest.raises(RuleConfigError, match="unknown key"):
        load_rules(path, warn=False)


def test_an_operator_inside_the_value_is_refused(tmp_path):
    """`">0.15"` is a string. It will never compare as a number."""
    path = write_config(
        tmp_path,
        """
        index:
          futures:
            share:
              value: 0.15
              operator: ">0.15"
              source: "SEBI 2025/79 para 5.5.2.1"
              verified: 2026-11-02
        """,
    )
    with pytest.raises(RuleConfigError, match="is not one of"):
        load_rules(path, warn=False)


def test_a_quoted_date_is_refused(tmp_path):
    path = write_config(
        tmp_path,
        """
        single_stock:
          ban:
            entry_utilisation:
              value: 0.95
              source: "SEBI 2025/79 para 5.2.6"
              verified: "2026-11-02"
        """,
    )
    with pytest.raises(RuleConfigError, match="plain YYYY-MM-DD date"):
        load_rules(path, warn=False)


def test_an_unverified_rule_carrying_a_value_is_refused(tmp_path):
    """The liability this config exists to prevent: a plausible number under an unknown rule."""
    path = write_config(
        tmp_path,
        """
        meta:
          unverified:
            - single_stock.ban.penalty_rate
        single_stock:
          ban:
            penalty_rate:
              value: 0.01
              source: "UNVERIFIED. The rate is set by the exchange"
              verified: null
        """,
    )
    with pytest.raises(RuleConfigError, match="must be null"):
        load_rules(path, warn=False)


def test_a_stale_unverified_list_is_refused(tmp_path):
    """A listed path that no longer exists means the rule quietly became evaluable.

    The threshold below is independently valid - it has a date - so the only fault in this
    config is the list naming something that is not there. Anything else in the fixture would
    trip a different check first and prove nothing about this one.
    """
    path = write_config(
        tmp_path,
        """
        meta:
          unverified:
            - single_stock.ban.penalty_rate_renamed
        single_stock:
          ban:
            penalty_rate:
              value: 0.01
              source: "NSE circular, para 1"
              verified: 2026-11-02
        """,
    )
    with pytest.raises(RuleConfigError, match="do not exist"):
        load_rules(path, warn=False)


def test_a_listed_rule_that_is_now_verified_is_refused(tmp_path):
    """The opposite drift: the source was found but the list was not updated."""
    path = write_config(
        tmp_path,
        """
        meta:
          unverified:
            - single_stock.ban.penalty_rate
        single_stock:
          ban:
            penalty_rate:
              value: 0.01
              source: "NSE circular, para 1"
              verified: 2026-11-02
        """,
    )
    with pytest.raises(RuleConfigError, match="Remove it from the list"):
        load_rules(path, warn=False)


def test_an_empty_block_is_refused(tmp_path):
    """`minutes:` with nothing after it. A blank is not a statement."""
    path = write_config(
        tmp_path,
        """
        mechanics:
          cure_period: {}
        """,
    )
    with pytest.raises(RuleConfigError, match="empty block"):
        load_rules(path, warn=False)


def test_unparseable_yaml_is_refused(tmp_path):
    """What the file looked like at 11:00 on 2 Nov: `key:"value"` with no space."""
    path = tmp_path / "rules.yaml"
    path.write_text('single_stock:\n  ban:\n    tested_at:"end_of_day"\n    source: x\n', "utf-8")
    with pytest.raises(RuleConfigError, match="not valid YAML"):
        load_rules(path, warn=False)


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(RuleConfigError, match="no rules config"):
        load_rules(tmp_path / "nope.yaml", warn=False)


# ---------------------------------------------------------------------------
# Threshold itself
# ---------------------------------------------------------------------------


def test_threshold_is_immutable():
    """A threshold handed to the engine must not be adjustable by the engine."""
    threshold = Threshold(
        path="x.y",
        value=0.95,
        source="SEBI 2025/79 para 5.2.6",
        verified=dt.date(2026, 11, 2),
        operator=">",
    )
    with pytest.raises(AttributeError):
        threshold.value = 0.90  # type: ignore[misc]
