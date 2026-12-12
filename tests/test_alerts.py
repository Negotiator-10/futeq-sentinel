"""The alert conditions (#033 item 8, E1 to E8): tests written first, by Claude, for Chintamani's
`alert_conditions()`.

The wording of each line is his. These assert the kind, the order, and what each line must
contain (the holder, the stock, the amount, the cause, the reason), never the exact sentence.

Every value is synthetic; the ISINs use the INE000 block that no real issuer has.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from sentinel.alerts import (
    KIND_ORDER, Alert, AlertInputs, AlertKind, CircularState, FlagDisagreement, alert_conditions,
)
from sentinel.circulars import StalenessStatus
from sentinel.engine import EntityLimitCheck, LimitCause, ReductionCheck
from sentinel.entities import TM_COMBINED_LIMIT_KEY, Category
from sentinel.monitor_types import Finding, Level, Monitor
from sentinel.penalty import Bound, EntityPenalty, NotPriced, PenaltyAmount, PenaltyResult
from sentinel.report import rupees
from sentinel.store import Refusal, RefusalStage, RunOutcome

D = dt.date(2026, 10, 30)
A, B, C = "INE000A01010", "INE000B01010", "INE000C01010"
SYMBOL = {A: "ALPHA", B: "BETA", C: "GAMMA"}
CLIENT = Category.CLIENT_NRI.limit_key
TM20 = Category.TM_PROPRIETARY.limit_key
TM30 = TM_COMBINED_LIMIT_KEY
SHARE = {CLIENT: Decimal("0.10"), TM20: Decimal("0.20"), TM30: Decimal("0.30")}
MWPL = 1_000_000

STALE_LINE = "**NSE circulars not checked since 2026-10-27** (3 sessions missed)."


def inputs(**over) -> AlertInputs:
    base = dict(day=D, outcome=RunOutcome.COMPLETED, symbol_of=SYMBOL)
    base.update(over)
    return AlertInputs(**base)


def kinds(alerts):
    return [a.kind for a in alerts]


def only(alerts, kind):
    return [a for a in alerts if a.kind is kind]


def breach7(holder, isin, limit_key, excess, cause=LimitCause.ACTIVE):
    limit = MWPL * SHARE[limit_key]
    excess = Decimal(excess)
    return EntityLimitCheck(D, holder, isin, limit_key, (("SYNTM", holder),), limit + excess, MWPL,
                            limit, excess, False, cause, "synthetic breach")


def penalty(holder, isin, limits, used, excess, amount, cause=LimitCause.ACTIVE):
    excess, amount = Decimal(excess), Decimal(amount)
    close = Decimal(100)
    value = excess * close
    pa = PenaltyAmount(value, value / 100, amount,
                       Bound.NONE if amount == value / 100 else
                       (Bound.FLOOR if amount > value / 100 else Bound.CAP))
    return EntityPenalty(D, holder, isin, tuple(sorted(limits)), used, excess, close, pa, cause)


def breach6(ucc, isin, reason="increased by 250 from 1000"):
    return ReductionCheck(D, "SYNTM", ucc, isin, Decimal(1000), Decimal(1000), Decimal(1250), False,
                          reason)


# -- nothing to alert -------------------------------------------------------------------------


def test_a_quiet_completed_day_gives_no_lines():
    assert alert_conditions(inputs()) == ()


def test_notices_and_per_stock_refusals_are_never_listed():
    """E3: counted by the message builder, not lines here."""
    quiet = inputs(findings=(Finding(Monitor.FUTEQ_JUMP, Level.NOTICE, A, "ALPHA", "a notice"),),
                   per_stock_refusals=(Refusal(D, RefusalStage.ROW7, A, "no MWPL"),))
    assert alert_conditions(quiet) == ()


# -- the run (E5, E6) -------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", [RunOutcome.REFUSED, RunOutcome.FAILED])
def test_a_run_that_did_not_complete_says_its_outcome_and_reason(outcome):
    (a,) = alert_conditions(inputs(outcome=outcome, reason="combineoi_30102026.zip is missing",
                                   symbol_of={}))
    assert a.kind is AlertKind.RUN
    assert outcome.value in a.text and "combineoi_30102026.zip is missing" in a.text


def test_a_run_that_did_not_complete_gives_only_the_run_and_stale_circulars():
    """E5: whatever else the inputs hold, a run that did not complete says only that."""
    got = alert_conditions(inputs(
        outcome=RunOutcome.REFUSED, reason="combineoi refused by the data-quality monitors",
        findings=(Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "40 rows short"),),
        whole_stage_refusals=(Refusal(D, RefusalStage.ROW6, "", "missing: x"),),
        circulars=(CircularState("NSE", StalenessStatus.STALE, STALE_LINE),)))
    assert kinds(got) == [AlertKind.RUN, AlertKind.CIRCULARS_STALE]


def test_an_abandoned_earlier_run_is_said_even_when_this_one_completed():
    """E6."""
    (a,) = alert_conditions(inputs(abandoned=1))
    assert a.kind is AlertKind.RUN and "crashed" in a.text


def test_an_abandoned_run_and_a_failed_run_are_two_run_lines():
    got = alert_conditions(inputs(outcome=RunOutcome.FAILED, reason="KeyError: 'x'", abandoned=2))
    assert kinds(got) == [AlertKind.RUN, AlertKind.RUN]
    assert any("crashed" in a.text for a in got) and any("KeyError" in a.text for a in got)


# -- disagreement with NSE (E2) ---------------------------------------------------------------


def test_a_missed_ban_and_a_false_ban_are_both_named():
    got = only(alert_conditions(inputs(scored=((A, False, True), (B, True, False), (C, True, True)))),
               AlertKind.NSE_DISAGREEMENT)
    assert len(got) == 2
    missed = [a for a in got if "ALPHA" in a.text]
    false = [a for a in got if "BETA" in a.text]
    assert len(missed) == 1 and "missed" in missed[0].text.lower()
    assert len(false) == 1 and "false" in false[0].text.lower()


def test_nses_flag_against_the_forecast_is_a_disagreement():
    got = only(alert_conditions(inputs(flags=(FlagDisagreement(C, True, False),))),
               AlertKind.NSE_DISAGREEMENT)
    assert len(got) == 1 and "GAMMA" in got[0].text and "NSE" in got[0].text


def test_agreement_is_not_an_alert():
    assert alert_conditions(inputs(scored=((A, True, True), (B, False, False)))) == ()


# -- row 7 with its penalty (E7) --------------------------------------------------------------


def test_a_row_7_breach_names_holder_stock_limit_excess_cause_and_penalty():
    p = penalty("C1", A, (CLIENT,), CLIENT, "3069.8", "5000", LimitCause.ACTIVE)
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("C1", A, CLIENT, "3069.8"),),
                                   penalties=PenaltyResult((p,))))
    assert a.kind is AlertKind.ROW7_BREACH
    for token in ("C1", "ALPHA", "client_nri", "3069.8", "active", rupees(Decimal(5000))):
        assert token in a.text, token


def test_a_tm_over_both_limits_on_one_stock_is_one_line_with_both_limits():
    p = penalty("SYNTM", B, (TM20, TM30), TM30, "5000", "5000", LimitCause.PASSIVE)
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("SYNTM", B, TM20, "3000", LimitCause.PASSIVE),
                                                  breach7("SYNTM", B, TM30, "5000", LimitCause.PASSIVE)),
                                   penalties=PenaltyResult((p,))))
    for token in ("SYNTM", "BETA", "tm_proprietary", "tm_prop_plus_client", "5000", "passive"):
        assert token in a.text, token


@pytest.mark.parametrize("priced", [True, False])
def test_a_tm_whose_two_breaches_differ_in_cause_is_said_active(priced):
    """#033 B: ACTIVE beats PASSIVE, from the penalty when priced and from the checks when not.
    The passive check comes first, so "the first check's cause" would say passive (mutation
    check, 19 Nov)."""
    checks = (breach7("SYNTM", B, TM30, "5000", LimitCause.PASSIVE),
              breach7("SYNTM", B, TM20, "3000", LimitCause.ACTIVE))
    result = (PenaltyResult((penalty("SYNTM", B, (TM20, TM30), TM30, "5000", "5000",
                                     LimitCause.ACTIVE),)) if priced
              else PenaltyResult((), (NotPriced(D, "SYNTM", B, "no CM close"),)))
    (a,) = alert_conditions(inputs(row7_breaches=checks, penalties=result))
    assert "active" in a.text and "passive" not in a.text


def test_the_excess_is_written_without_trailing_zeros():
    """Row 7's excess carries Contract_Delta's eight places; the line shows 81692.5, as the
    report's _qty() does."""
    p = penalty("C1", A, (CLIENT,), CLIENT, "81692.50000000", "100000")
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("C1", A, CLIENT, "81692.50000000"),),
                                   penalties=PenaltyResult((p,))))
    assert "by 81692.5 shares" in a.text and "81692.50000000" not in a.text


def test_an_unpriced_breach_says_not_priced_and_why():
    reason = f"no CM close for {A} on {D}"
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("C1", A, CLIENT, "100"),),
                                   penalties=PenaltyResult((), (NotPriced(D, "C1", A, reason),))))
    assert "not priced" in a.text and reason in a.text


def test_a_refused_penalty_stage_says_penalties_refused_and_why():
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("C1", A, CLIENT, "100"),),
                                   penalty_refused="missing: BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip"))
    assert "penalties refused" in a.text
    assert "missing: BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip" in a.text


def test_two_holders_on_one_stock_are_two_lines():
    pa = penalty("C1", A, (CLIENT,), CLIENT, "100", "5000")
    pb = penalty("SYNTM", A, (TM30,), TM30, "100", "5000")
    got = alert_conditions(inputs(row7_breaches=(breach7("C1", A, CLIENT, "100"),
                                                 breach7("SYNTM", A, TM30, "100")),
                                  penalties=PenaltyResult((pa, pb))))
    assert kinds(got) == [AlertKind.ROW7_BREACH, AlertKind.ROW7_BREACH]


def test_a_stock_with_no_symbol_is_named_by_its_isin():
    unknown = "INE000Z01010"
    p = penalty("C1", unknown, (CLIENT,), CLIENT, "100", "5000")
    (a,) = alert_conditions(inputs(row7_breaches=(breach7("C1", unknown, CLIENT, "100"),),
                                   penalties=PenaltyResult((p,))))
    assert unknown in a.text


# -- row 6, refusals, monitors ----------------------------------------------------------------


def test_a_row_6_breach_names_the_account_stock_and_reason():
    (a,) = alert_conditions(inputs(row6_breaches=(breach6("C1", A),)))
    assert a.kind is AlertKind.ROW6_BREACH
    for token in ("SYNTM/C1", "ALPHA", "increased by 250 from 1000"):
        assert token in a.text, token


def test_a_whole_stage_refusal_names_its_stage_and_reason():
    (a,) = alert_conditions(inputs(whole_stage_refusals=(
        Refusal(D, RefusalStage.ROW7, "", "position in unknown account: X9"),)))
    assert a.kind is AlertKind.STAGE_REFUSED
    assert "row7" in a.text and "position in unknown account: X9" in a.text


def test_monitor_refuses_and_alerts_are_lines_and_a_file_finding_says_the_file():
    got = alert_conditions(inputs(findings=(
        Finding(Monitor.FUTEQ_JUMP, Level.ALERT, B, "BETA", "FutEq OI jumped 40 points"),
        Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "15 rows fewer than yesterday"),
        Finding(Monitor.FUTEQ_JUMP, Level.NOTICE, A, "ALPHA", "a notice"))))
    assert kinds(got) == [AlertKind.MONITOR_REFUSE, AlertKind.MONITOR_ALERT]
    assert "the file" in got[0].text and "15 rows fewer than yesterday" in got[0].text
    assert "BETA" in got[1].text and "FutEq OI jumped 40 points" in got[1].text


# -- the forecast (E1) ------------------------------------------------------------------------


def test_entries_and_exits_are_changes_and_a_held_ban_is_not():
    got = only(alert_conditions(inputs(official={A: False, B: True, C: True},
                                       forecast={A: True, B: False, C: True})),
               AlertKind.FORECAST_CHANGE)
    assert len(got) == 2
    enters = [a for a in got if "ALPHA" in a.text]
    exits = [a for a in got if "BETA" in a.text]
    assert len(enters) == 1 and "enters" in enters[0].text
    assert len(exits) == 1 and "exits" in exits[0].text


def test_no_official_state_gives_one_not_judged_line_naming_every_forecast_ban():
    """E1."""
    got = only(alert_conditions(inputs(official=None, forecast={A: True, B: False, C: True})),
               AlertKind.FORECAST_CHANGE)
    assert len(got) == 1
    assert "not judged" in got[0].text
    assert "ALPHA" in got[0].text and "GAMMA" in got[0].text and "BETA" not in got[0].text


def test_no_forecast_gives_no_forecast_line():
    assert only(alert_conditions(inputs(official={A: True}, forecast=None)),
                AlertKind.FORECAST_CHANGE) == []


def test_a_stock_only_in_the_forecast_that_is_banned_enters():
    """A new stock has no official state on D; banned for D+1 is an entry."""
    got = only(alert_conditions(inputs(official={}, forecast={A: True})), AlertKind.FORECAST_CHANGE)
    assert len(got) == 1 and "enters" in got[0].text


# -- circulars (E8) ---------------------------------------------------------------------------


def test_only_stale_sources_alert_and_with_the_headers_own_line():
    got = alert_conditions(inputs(circulars=(
        CircularState("NSE", StalenessStatus.STALE, STALE_LINE),
        CircularState("NSE Clearing", StalenessStatus.CURRENT, "fine"),
        CircularState("SEBI", StalenessStatus.NOT_TRACKED, "not tracked"))))
    assert got == (Alert(AlertKind.CIRCULARS_STALE, STALE_LINE),)


# -- order (E4) and determinism ---------------------------------------------------------------


def everything(**over):
    p = penalty("C1", A, (CLIENT,), CLIENT, "100", "5000")
    base = dict(
        abandoned=1, scored=((B, False, True),),
        row7_breaches=(breach7("C1", A, CLIENT, "100"),), penalties=PenaltyResult((p,)),
        row6_breaches=(breach6("C2", C), breach6("C1", B)),
        whole_stage_refusals=(Refusal(D, RefusalStage.FUTEQ, "", "inputs missing: F&O bhavcopy"),),
        findings=(Finding(Monitor.FUTEQ_JUMP, Level.ALERT, B, "BETA", "jumped"),
                  Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "rows short")),
        official={A: False}, forecast={A: True},
        circulars=(CircularState("SEBI", StalenessStatus.STALE, "**SEBI circulars not checked**"),))
    base.update(over)
    return inputs(**base)


def test_the_lines_come_in_e4s_order_worst_first():
    got = alert_conditions(everything())
    order = [KIND_ORDER.index(k) for k in kinds(got)]
    assert order == sorted(order)
    assert kinds(got)[0] is AlertKind.RUN and kinds(got)[-1] is AlertKind.CIRCULARS_STALE
    assert set(kinds(got)) == set(AlertKind)              # every kind is reachable


def test_within_a_kind_the_lines_are_sorted_by_text():
    got = only(alert_conditions(everything()), AlertKind.ROW6_BREACH)
    assert [a.text for a in got] == sorted(a.text for a in got) and len(got) == 2


def test_the_same_inputs_in_another_order_give_the_same_lines():
    """Item 9: the message, and so its hash, depends only on the results."""
    one = everything()
    two = everything(row6_breaches=tuple(reversed(one.row6_breaches)),
                     findings=tuple(reversed(one.findings)))
    assert alert_conditions(one) == alert_conditions(two)


def test_the_result_is_a_tuple_of_alerts():
    got = alert_conditions(everything())
    assert isinstance(got, tuple) and all(isinstance(a, Alert) for a in got)


# -- the input type's own checks (plumbing) ---------------------------------------------------


def test_the_inputs_refuse_what_cannot_happen():
    with pytest.raises(ValueError):
        inputs(outcome=RunOutcome.RUNNING)
    with pytest.raises(ValueError):
        inputs(outcome=RunOutcome.REFUSED)                       # no reason
    with pytest.raises(ValueError):
        inputs(reason="a completed run has no reason")
    with pytest.raises(ValueError):
        inputs(whole_stage_refusals=(Refusal(D, RefusalStage.ROW7, A, "per stock"),))
    with pytest.raises(ValueError):
        inputs(per_stock_refusals=(Refusal(D, RefusalStage.ROW7, "", "whole stage"),))
