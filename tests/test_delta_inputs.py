"""The delta harness's inputs (DECISIONS.md #024): the repo-rate loader, config/deltas.yaml,
DeltaFactors.items() and the input builder.

The builder gathers what the delta functions will need for each contract in NSE's
Contract_Delta file and calls none of them. Every value it cannot fill is a NotComputable with
its reason, never a default. Synthetic rows are built directly as the readers' types; the tests
at the end use the real files in data/ and skip without them.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.book import DeltaFactors, Instrument, load_delta_factors
from sentinel.calendar import load_calendar
from sentinel.delta_inputs import (
    DeltaConfig, ForwardSource, Group, Listing, build_inputs, load_day, load_delta_config,
    load_repo_rate,
)
from sentinel.delta_types import NotComputable, Underlying
from sentinel.parsers import CmRow, FoBhavRow, FovoltRow
from sentinel.rules import load_rules

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
RULES_PATH = REPO / "config" / "rules.yaml"
DELTAS_PATH = REPO / "config" / "deltas.yaml"

D = dt.date(2026, 11, 3)            # a Tuesday
PREV = dt.date(2026, 11, 2)         # its previous trading day
EXP = dt.date(2026, 11, 24)


# ---------------------------------------------------------------------------
# DeltaFactors.items()
# ---------------------------------------------------------------------------

def test_delta_factors_items_lists_every_contract_and_factor():
    k1 = ("ALPHA", Instrument.CE, EXP, Decimal("100"))
    k2 = ("ALPHA", Instrument.FUT, EXP, Decimal(0))
    factors = DeltaFactors(D, {k1: Decimal("0.5"), k2: Decimal("1")})
    items = factors.items()
    assert dict(items) == {k1: Decimal("0.5"), k2: Decimal("1")}
    assert len(items) == len(factors) == 2


def test_delta_factors_items_cannot_change_the_factors():
    k1 = ("ALPHA", Instrument.CE, EXP, Decimal("100"))
    factors = DeltaFactors(D, {k1: Decimal("0.5")})
    items = factors.items()
    assert isinstance(items, tuple)
    with pytest.raises((TypeError, AttributeError)):
        items[0] = (k1, Decimal("0.9"))
    assert factors.factor(*k1) == Decimal("0.5")


# ---------------------------------------------------------------------------
# The repo rate
# ---------------------------------------------------------------------------

RATE_HEADER = "effective_from,rate_percent,source,checked"


def write_rates(tmp_path, lines, header=RATE_HEADER):
    path = tmp_path / "repo_rate.csv"
    path.write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
    return path


def test_the_real_repo_rate_is_a_fraction():
    rates = load_repo_rate()
    assert rates.rate_on(dt.date(2026, 10, 30)) == 0.055
    assert rates.rate_on(D) == 0.055


def test_the_percent_is_divided_by_100_not_passed_through(tmp_path):
    rates = load_repo_rate(write_rates(tmp_path, ['2026-10-07,5.50,"RBI, 7 Oct",checked']))
    rate = rates.rate_on(D)
    assert rate == 0.055 and type(rate) is float
    assert rate < 1


def test_the_rate_is_the_latest_on_or_before_the_day(tmp_path):
    rates = load_repo_rate(write_rates(tmp_path, [
        "2026-06-01,6.00,RBI June,checked", "2026-10-07,5.50,RBI October,checked"]))
    assert rates.rate_on(dt.date(2026, 10, 6)) == 0.06
    assert rates.rate_on(dt.date(2026, 10, 7)) == 0.055
    assert rates.rate_on(dt.date(2026, 10, 8)) == 0.055
    assert rates.rate_on(dt.date(2026, 6, 1)) == 0.06


def test_a_day_before_the_first_rate_is_refused(tmp_path):
    rates = load_repo_rate(write_rates(tmp_path, ["2026-10-07,5.50,RBI,checked"]))
    with pytest.raises(ValueError, match="before"):
        rates.rate_on(dt.date(2026, 10, 6))


@pytest.mark.parametrize("rate", ["", "abc", "nan", "inf", "0", "-1", "100", "150", "1_000"])
def test_a_rate_that_is_not_a_percentage_above_zero_and_below_100_is_refused(tmp_path, rate):
    with pytest.raises(ValueError, match="rate_percent"):
        load_repo_rate(write_rates(tmp_path, [f"2026-10-07,{rate},RBI,checked"]))


@pytest.mark.parametrize("day", ["", "07-10-2026", "2026-02-30"])
def test_an_unreadable_effective_date_is_refused(tmp_path, day):
    with pytest.raises(ValueError, match="effective_from"):
        load_repo_rate(write_rates(tmp_path, [f"{day},5.50,RBI,checked"]))


def test_a_rate_with_no_source_is_refused(tmp_path):
    with pytest.raises(ValueError, match="source"):
        load_repo_rate(write_rates(tmp_path, ["2026-10-07,5.50,  ,checked"]))


def test_a_date_listed_twice_is_refused(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        load_repo_rate(write_rates(tmp_path, ["2026-10-07,5.50,RBI,c", "2026-10-07,5.25,RBI,c"]))


def test_dates_out_of_order_are_refused(tmp_path):
    with pytest.raises(ValueError, match="order"):
        load_repo_rate(write_rates(tmp_path, ["2026-10-07,5.50,RBI,c", "2026-06-01,6.00,RBI,c"]))


def test_a_rate_file_missing_a_column_is_refused(tmp_path):
    with pytest.raises(ValueError, match="missing column"):
        load_repo_rate(write_rates(tmp_path, ["2026-10-07,5.50"], header="effective_from,rate_percent"))


def test_a_rate_file_with_no_rows_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no rates"):
        load_repo_rate(write_rates(tmp_path, []))


def test_a_missing_rate_file_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no repo-rate file"):
        load_repo_rate(tmp_path / "nothing.csv")


# ---------------------------------------------------------------------------
# config/deltas.yaml
# ---------------------------------------------------------------------------

def write_config(tmp_path, old=None, new=None):
    text = DELTAS_PATH.read_text(encoding="utf-8")
    if old is not None:
        assert text.count(old) == 1, f"{old!r} is in deltas.yaml {text.count(old)} times"
        text = text.replace(old, new)
    path = tmp_path / "deltas.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_real_config_loads():
    c = load_delta_config()
    assert isinstance(c, DeltaConfig)
    assert c.tolerance == 1e-6
    assert c.bands == (1e-6, 1e-4, 1e-3, 1e-2)
    assert c.moneyness_edges == (0.90, 0.97, 1.03, 1.10)
    assert c.days_to_expiry_edges == (7, 30, 90)
    assert c.valuation_candidates == (dt.time(15, 40), dt.time(15, 30))
    assert (c.sweep_from, c.sweep_to) == (dt.time(15, 0), dt.time(16, 0))
    assert c.bse_indices == frozenset({"BANKEX", "FOCIT", "SENSEX", "SENSEX50", "SX40"})


def test_an_exponent_without_a_dot_is_refused_not_read_as_text(tmp_path):
    """PyYAML reads 1e-6 as the string '1e-6'. Refused, so it cannot become a tolerance."""
    with pytest.raises(ValueError, match="tolerance"):
        load_delta_config(write_config(tmp_path, "value: 1.0e-6\n", "value: 1e-6\n"))


def test_an_unquoted_time_is_refused_not_read_as_940(tmp_path):
    """PyYAML reads 15:40 unquoted as 940, base 60. Refused, so it cannot become a time."""
    with pytest.raises(ValueError, match="valuation_time"):
        load_delta_config(write_config(tmp_path, 'candidates: ["15:40", "15:30"]',
                                       'candidates: [15:40, "15:30"]'))


@pytest.mark.parametrize("old, new, words", [
    ("tolerance:\n", "tolerence:\n", "keys"),
    ("bands:\n  value", "bands:\n  vaule", "bands"),
    ("value: [7, 30, 90]\n  reason:", "value: [7, 30, 90]\n  reasons:", "days_to_expiry_edges"),
])
def test_a_misspelt_or_missing_key_is_refused(tmp_path, old, new, words):
    with pytest.raises(ValueError, match=words):
        load_delta_config(write_config(tmp_path, old, new))


def test_a_blank_reason_is_refused(tmp_path):
    text = DELTAS_PATH.read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if l.lstrip().startswith('reason: "Counts within'))
    with pytest.raises(ValueError, match="bands"):
        load_delta_config(write_config(tmp_path, line, '  reason: "  "'))


@pytest.mark.parametrize("old, new, words", [
    ("value: 1.0e-6\n", "value: 0.0\n", "tolerance"),
    ("value: 1.0e-6\n", "value: -1.0e-6\n", "tolerance"),
    ("value: 1.0e-6\n", "value: true\n", "tolerance"),
    ("[1.0e-6, 1.0e-4, 1.0e-3, 1.0e-2]", "[1.0e-4, 1.0e-6, 1.0e-3, 1.0e-2]", "bands"),
    ("[1.0e-6, 1.0e-4, 1.0e-3, 1.0e-2]", "[]", "bands"),
    ("[0.90, 0.97, 1.03, 1.10]", "[0.90, 0.90, 1.03, 1.10]", "moneyness_edges"),
    ("[0.90, 0.97, 1.03, 1.10]", "[0.0, 0.97, 1.03, 1.10]", "moneyness_edges"),
    ("[7, 30, 90]", "[7, true, 90]", "days_to_expiry_edges"),
    ('sweep_from: "15:00"', 'sweep_from: "16:30"', "valuation_time"),
    ('candidates: ["15:40", "15:30"]', 'candidates: ["15:40", "16:30"]', "valuation_time"),
    ('candidates: ["15:40", "15:30"]', 'candidates: ["15:40", "15:40"]', "valuation_time"),
    ('candidates: ["15:40", "15:30"]', 'candidates: ["3:40 pm"]', "valuation_time"),
    ("[BANKEX, FOCIT, SENSEX, SENSEX50, SX40]", "[BANKEX, BANKEX]", "bse_indices"),
    ("[BANKEX, FOCIT, SENSEX, SENSEX50, SX40]", "[bankex]", "bse_indices"),
    ("[BANKEX, FOCIT, SENSEX, SENSEX50, SX40]", "[BANKEX, '']", "bse_indices"),
    ("  verified: null\n", "", "bse_indices"),
])
def test_a_value_that_cannot_be_right_is_refused(tmp_path, old, new, words):
    with pytest.raises(ValueError, match=words):
        load_delta_config(write_config(tmp_path, old, new))


def test_a_missing_config_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no delta config"):
        load_delta_config(tmp_path / "nothing.yaml")


# ---------------------------------------------------------------------------
# The builder: synthetic rows
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rules():
    return load_rules(warn=False)


@pytest.fixture(scope="module")
def calendar():
    return load_calendar()


@pytest.fixture(scope="module")
def config():
    return load_delta_config()


@pytest.fixture(scope="module")
def rates():
    return load_repo_rate()


def bhav(symbol="ALPHA", instrument=Instrument.CE, strike="100", *, underlying=Underlying.STOCK,
         close=5.10, settlement=5.15, und=101.20, volume=12, expiry=EXP, day=D):
    strike = Decimal(0) if instrument is Instrument.FUT else Decimal(strike)
    return FoBhavRow(day, symbol, instrument, expiry, strike, underlying, close, settlement, und,
                     volume, 0)


def vol(symbol="ALPHA", day=D, close=100.0, f=0.30, n=0.32):
    return FovoltRow(day, symbol, close, f, n)


def key(symbol="ALPHA", instrument=Instrument.CE, strike="100", expiry=EXP):
    return (symbol, instrument, expiry, Decimal(0) if instrument is Instrument.FUT else Decimal(strike))


def build(rules, calendar, config, rates, *, contracts, rows=(), today=None, prev=None, cm=None,
          day=D, cd_day=None, no_prev=False):
    """Run the builder over synthetic inputs. `contracts` maps key -> NSE factor text.
    `no_prev` passes no previous-day FOVOLT at all."""
    symbols = {k[0] for k in contracts}
    today = {s: vol(s, day, close=100.0) for s in symbols} if today is None else today
    prev = {s: vol(s, PREV, close=99.0, f=0.30, n=0.32) for s in symbols} if prev is None else prev
    prev = None if no_prev else prev
    factors = DeltaFactors(cd_day or day, {k: Decimal(v) for k, v in contracts.items()})
    return {i.key: i for i in build_inputs(
        day, contract_delta=factors, fo_bhav={r.key: r for r in rows}, fovolt_day=today,
        fovolt_prev=prev, cm=cm, rules=rules, rates=rates, config=config, calendar=calendar)}


@pytest.fixture
def run(rules, calendar, config, rates):
    return lambda **kw: build(rules, calendar, config, rates, **kw)


def test_one_input_per_contract_delta_row(run):
    contracts = {key(): "0.51234567", key(instrument=Instrument.PE): "-0.48765433",
                 key(instrument=Instrument.FUT): "1.00000000"}
    got = run(contracts=contracts, rows=[bhav(), bhav(instrument=Instrument.PE),
                                         bhav(instrument=Instrument.FUT, close=101.9)])
    assert set(got) == set(contracts)
    assert got[key()].nse_factor == 0.51234567 and type(got[key()].nse_factor) is float
    assert got[key()].trade_date == D


def test_the_group_comes_from_the_bhavcopy_or_the_declared_bse_list(run):
    contracts = {key("ALPHA"): "0.5", key("IDXA", strike="25000"): "0.5",
                 key("SENSEX", strike="80000"): "0.5", key("ZETA"): "0.5"}
    rows = [bhav("ALPHA"), bhav("IDXA", strike="25000", underlying=Underlying.INDEX)]
    got = run(contracts=contracts, rows=rows)
    assert got[key("ALPHA")].group is Group.STOCK
    assert got[key("IDXA", strike="25000")].group is Group.NSE_INDEX
    assert got[key("SENSEX", strike="80000")].group is Group.BSE_INDEX
    unknown = got[key("ZETA")].group
    assert isinstance(unknown, NotComputable) and "underlying type unknown" in unknown.reason


def test_a_group_is_read_from_any_row_of_the_symbol(run):
    """A contract NSE did not list (a Thursday expiry) still takes its symbol's group."""
    thursday = dt.date(2026, 11, 26)
    got = run(contracts={key(expiry=thursday): "0.5"}, rows=[bhav()])
    assert got[key(expiry=thursday)].group is Group.STOCK


def test_a_declared_bse_index_that_nse_lists_is_refused(run):
    with pytest.raises(ValueError, match="SENSEX"):
        run(contracts={key("SENSEX"): "0.5"}, rows=[bhav("SENSEX", underlying=Underlying.INDEX)])


def test_a_symbol_listed_as_both_index_and_stock_is_refused(run):
    rows = [bhav(), bhav(instrument=Instrument.PE, underlying=Underlying.INDEX)]
    with pytest.raises(ValueError, match="ALPHA"):
        run(contracts={key(): "0.5"}, rows=rows)


def test_the_vol_is_the_trade_dates_as_rules_yaml_records(run):
    """contract_delta_file_vol_day is "trade_date": NSE's end-of-day file uses its own day's
    vol (observed 16 Nov 2026, #024), not the SOPs' T-1."""
    today = {"ALPHA": vol(day=D, f=0.99, n=0.98)}
    prev = {"ALPHA": vol(day=PREV, f=0.30, n=0.32)}
    got = run(contracts={key(): "0.5"}, rows=[bhav()], today=today, prev=prev)[key()]
    assert (got.vol_f, got.vol_n) == (0.99, 0.98)


def test_with_the_trade_dates_vol_no_previous_file_is_needed(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav()], no_prev=True)[key()]
    assert got.vol_n == 0.32


def _sop_rules(tmp_path):
    return _rules_with(tmp_path, 'value: "trade_date"', 'value: "previous_trading_day"')


def test_with_the_sops_reading_the_vol_is_the_previous_trading_days(tmp_path, calendar, config, rates):
    today = {"ALPHA": vol(day=D, f=0.99, n=0.98)}
    prev = {"ALPHA": vol(day=PREV, f=0.30, n=0.32)}
    got = build(_sop_rules(tmp_path), calendar, config, rates, contracts={key(): "0.5"},
                rows=[bhav()], today=today, prev=prev)[key()]
    assert (got.vol_f, got.vol_n) == (0.30, 0.32)


def test_with_the_sops_reading_a_missing_previous_file_is_refused(tmp_path, calendar, config, rates):
    with pytest.raises(ValueError, match="previous trading day"):
        build(_sop_rules(tmp_path), calendar, config, rates, contracts={key(): "0.5"},
              rows=[bhav()], no_prev=True)


def test_with_the_sops_reading_a_previous_file_from_the_wrong_day_is_refused(
        tmp_path, calendar, config, rates):
    with pytest.raises(ValueError, match="2026-10-30"):
        build(_sop_rules(tmp_path), calendar, config, rates, contracts={key(): "0.5"},
              rows=[bhav()], prev={"ALPHA": vol(day=dt.date(2026, 10, 30))})


def test_an_unknown_vol_day_is_refused(tmp_path, calendar, config, rates):
    rules = _rules_with(tmp_path, 'value: "trade_date"', 'value: "yesterday"')
    with pytest.raises(ValueError, match="yesterday"):
        build(rules, calendar, config, rates, contracts={key(): "0.5"}, rows=[bhav()])


def test_a_missing_vol_names_the_vol_day(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav()], today={})[key()]
    assert "no FOVOLT row for 2026-11-03" in got.vol_n.reason


#: The four groups' contracts: a stock, an NSE index, a declared BSE index, and a symbol no file
#: places, which gets no vol rule.
_BY_GROUP = {key("ALPHA"): "0.5", key("IDXA"): "0.5", key("SENSEX"): "0.5", key("ZETA"): "0.5"}
_BY_GROUP_ROWS = (bhav("ALPHA"), bhav("IDXA", underlying=Underlying.INDEX))

#: rules.yaml's end-of-day vol column key, as written, so a test can change one entry of it.
_VOL_COLUMN = ('contract_delta_file_vol_column:\n'
               '      value:\n'
               '        index: "N"\n'
               '        stock: "N"')


def test_the_vol_rule_is_the_end_of_day_files_column_by_group(run):
    """#024 item 13: rules.yaml contract_delta_file_vol_column, observed on 30 Oct and 3 Nov,
    gives N for every group. A stock is N with nothing passed explicitly; the SOP's F is still
    reachable as the scorer's vol="F"."""
    got = run(contracts=_BY_GROUP, rows=_BY_GROUP_ROWS)
    assert got[key("ALPHA")].vol_rule == "N"
    assert got[key("IDXA")].vol_rule == "N"
    assert got[key("SENSEX")].vol_rule == "N"
    assert got[key("ZETA")].vol_rule is None


def _rules_with(tmp_path, old, new):
    text = RULES_PATH.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path = tmp_path / "rules.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return load_rules(path, warn=False)


def test_the_vol_rule_is_read_from_the_end_of_day_key_per_group(tmp_path, calendar, config, rates):
    """The key, not a constant, sets the column: change its stock entry and only stocks move."""
    rules = _rules_with(tmp_path, _VOL_COLUMN, _VOL_COLUMN.replace('stock: "N"', 'stock: "F"'))
    got = build(rules, calendar, config, rates, contracts=_BY_GROUP, rows=_BY_GROUP_ROWS)
    assert got[key("ALPHA")].vol_rule == "F"
    assert got[key("IDXA")].vol_rule == "N"
    assert got[key("SENSEX")].vol_rule == "N"


def test_the_sop_rows_do_not_set_the_end_of_day_column(tmp_path, calendar, config, rates):
    """volatility_basis_index and _stock are the circulars' reading, for intraday snapshots. With
    the index row reworded to the underlying-only basis (F), the end-of-day file is still N."""
    rules = _rules_with(tmp_path,
                        'value: "t_minus_1_eod_higher_of_underlying_and_futures_annualised"',
                        'value: "t_minus_1_eod_underlying_annualised"')
    got = build(rules, calendar, config, rates, contracts=_BY_GROUP, rows=_BY_GROUP_ROWS)
    assert got[key("IDXA")].vol_rule == "N"
    assert got[key("ALPHA")].vol_rule == "N"


@pytest.mark.parametrize("new, words", [
    (_VOL_COLUMN.replace('stock: "N"', 'stock: "L"'), "'L'"),
    (_VOL_COLUMN.replace('stock: "N"', 'stock: "implied"'), "'implied'"),
    (_VOL_COLUMN.replace('\n        stock: "N"', ''), "stock"),
    (_VOL_COLUMN + '\n        bse_index: "N"', "bse_index"),
    ('contract_delta_file_vol_column:\n      value: "N"', "index"),
    # A number is what the map check alone refuses: set() of a string is still a set, and the
    # group check catches it, but set(5) is a TypeError, not a refusal that says what is wrong.
    ('contract_delta_file_vol_column:\n      value: 5', "is 5"),
], ids=["column L", "not a column", "stock missing", "unknown group", "a bare string",
        "a number"])
def test_an_end_of_day_column_the_builder_cannot_read_is_refused(tmp_path, calendar, config, rates,
                                                                  new, words):
    """A column other than F or N, a group missing or unknown, or a bare value: each is refused
    with what was wrong, never defaulted to a column."""
    rules = _rules_with(tmp_path, _VOL_COLUMN, new)
    with pytest.raises(ValueError, match=words):
        build(rules, calendar, config, rates, contracts={key(): "0.5"}, rows=[bhav()])


def test_the_end_time_is_read_from_rules_yaml_by_underlying(tmp_path, calendar, config, rates):
    old = 'expiry_day_end_time_stock:\n      value: "15:40"'
    rules = _rules_with(tmp_path, old, old.replace('"15:40"', '"15:30"'))
    got = build(rules, calendar, config, rates, contracts={key("ALPHA"): "0.5", key("IDXA"): "0.5"},
                rows=[bhav("ALPHA"), bhav("IDXA", underlying=Underlying.INDEX)])
    assert got[key("ALPHA")].expiry_day_end == dt.time(15, 30)
    assert got[key("IDXA")].expiry_day_end == dt.time(15, 40)


# ---------------------------------------------------------------------------
# Listing: where the contract sits against NSE's bhavcopy (#024 item 11)
# ---------------------------------------------------------------------------

def test_a_contract_in_the_bhavcopy_is_nse_listed(run):
    got = run(contracts={key(): "0.5", key(instrument=Instrument.FUT): "1"},
              rows=[bhav(), bhav(instrument=Instrument.FUT, close=101.9)])
    assert got[key()].listing is Listing.NSE_LISTED
    assert got[key(instrument=Instrument.FUT)].listing is Listing.NSE_LISTED


def test_a_strike_the_bhavcopy_does_not_list_on_one_of_its_expiries_is_an_nse_expiry(run):
    got = run(contracts={key(strike="100"): "0.5", key(strike="140"): "0.1",
                         key(instrument=Instrument.PE, strike="100"): "-0.5"},
              rows=[bhav(strike="100")])
    assert got[key(strike="100")].listing is Listing.NSE_LISTED
    assert got[key(strike="140")].listing is Listing.NSE_EXPIRY_UNLISTED_STRIKE
    # the bhavcopy lists the call at 100, not the put: the put is still on an NSE expiry
    assert (got[key(instrument=Instrument.PE, strike="100")].listing
            is Listing.NSE_EXPIRY_UNLISTED_STRIKE)


def test_an_expiry_the_bhavcopy_does_not_list_for_the_symbol_is_another_expiry(run):
    thursday = dt.date(2026, 11, 26)
    got = run(contracts={key("ALPHA"): "0.5", key("ALPHA", expiry=thursday): "0.5",
                         key("BETA", expiry=thursday): "0.5"},
              rows=[bhav("ALPHA"), bhav("BETA"), bhav("GAMMA", expiry=thursday)])
    assert got[key("ALPHA", expiry=thursday)].listing is Listing.OTHER_EXPIRY
    # GAMMA's Thursday is in the bhavcopy, but not BETA's: the expiry is per symbol
    assert got[key("BETA", expiry=thursday)].listing is Listing.OTHER_EXPIRY


def test_a_symbol_the_bhavcopy_does_not_list_is_another_expiry(run):
    got = run(contracts={key("SENSEX", strike="80000"): "0.5"}, rows=[bhav()])
    assert got[key("SENSEX", strike="80000")].listing is Listing.OTHER_EXPIRY


def test_the_rate_is_the_days_repo_rate_as_a_fraction(run):
    assert run(contracts={key(): "0.5"}, rows=[bhav()])[key()].rate == 0.055


def test_an_index_has_one_spot_candidate_and_a_stock_three(run):
    cm = {"ALPHA": CmRow(D, "ALPHA", 101.25, "INE000A01010")}
    got = run(contracts={key("ALPHA"): "0.5", key("IDXA"): "0.5", key("SENSEX"): "0.5"},
              rows=[bhav("ALPHA", und=101.20), bhav("IDXA", underlying=Underlying.INDEX)],
              today={"ALPHA": vol("ALPHA", close=101.20), "IDXA": vol("IDXA", close=25010.5),
                     "SENSEX": vol("SENSEX", close=80100.0)}, cm=cm)
    assert dict(got[key("ALPHA")].spots) == {"fovolt_a": 101.20, "undrlyg_pric": 101.20,
                                             "cm_close": 101.25}
    assert dict(got[key("IDXA")].spots) == {"fovolt_a": 25010.5}
    assert dict(got[key("SENSEX")].spots) == {"fovolt_a": 80100.0}


def test_with_no_cm_file_the_cm_candidate_is_not_offered(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav()])
    assert set(got[key()].spots) == {"fovolt_a", "undrlyg_pric"}


def test_the_spot_is_todays_fovolt_close_not_yesterdays(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav()],
              today={"ALPHA": vol(day=D, close=101.0)}, prev={"ALPHA": vol(day=PREV, close=97.0)})
    assert got[key()].spots["fovolt_a"] == 101.0


def test_the_spots_cannot_be_changed(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav()])[key()]
    with pytest.raises(TypeError):
        got.spots["fovolt_a"] = 1.0


def test_missing_spots_and_vols_are_not_computable_with_their_reason(run):
    thursday = dt.date(2026, 11, 26)
    got = run(contracts={key("ALPHA"): "0.5", key("BETA", expiry=thursday): "0.5"},
              rows=[bhav("ALPHA"), bhav("BETA", expiry=EXP, und=55.0)],
              today={"BETA": vol("BETA")}, prev={"BETA": vol("BETA", day=PREV)},
              cm={"BETA": CmRow(D, "BETA", 55.05, "INE000B01010")})
    alpha = got[key("ALPHA")]
    assert "no FOVOLT row" in alpha.spots["fovolt_a"].reason
    assert "no FOVOLT row" in alpha.vol_f.reason and "no FOVOLT row" in alpha.vol_n.reason
    assert "no CM EQ row" in alpha.spots["cm_close"].reason
    beta = got[key("BETA", expiry=thursday)]                 # not in the bhavcopy itself
    assert beta.spots["undrlyg_pric"] == 55.0                # but its symbol is


def test_a_symbol_whose_underlying_price_differs_across_rows_is_not_computable(run):
    rows = [bhav(und=101.20), bhav(instrument=Instrument.PE, und=101.25)]
    got = run(contracts={key(): "0.5"}, rows=rows)[key()]
    assert "UndrlygPric differs" in got.spots["undrlyg_pric"].reason


def test_a_readers_not_computable_is_passed_through_unchanged(run):
    blank = NotComputable("FOVOLT column F: blank", detail="FOVOLT_02112026.csv line 9: ''")
    got = run(contracts={key(): "0.5"}, rows=[bhav()],
              today={"ALPHA": FovoltRow(D, "ALPHA", 101.2, blank, 0.32)})[key()]
    assert got.vol_f is blank and got.vol_n == 0.32


def test_a_traded_option_has_its_close_and_settlement(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav(close=5.10, settlement=5.15, volume=12)])[key()]
    assert (got.option_close, got.option_settlement) == (5.10, 5.15)


def test_an_untraded_option_has_no_price(run):
    got = run(contracts={key(): "0.5"}, rows=[bhav(volume=0)])[key()]
    for value in (got.option_close, got.option_settlement):
        assert isinstance(value, NotComputable) and "no traded price: volume 0" in value.reason


def test_an_unreadable_volume_leaves_the_option_without_a_price(run):
    bad = NotComputable("FO bhavcopy TtlTradgVol: blank", detail="line 4")
    got = run(contracts={key(): "0.5"}, rows=[bhav(volume=bad)])[key()]
    assert got.option_close is bad and got.option_settlement is bad


def test_an_unreadable_close_does_not_cost_the_settlement(run):
    bad = NotComputable("FO bhavcopy ClsPric: blank", detail="line 4")
    got = run(contracts={key(): "0.5"}, rows=[bhav(close=bad)])[key()]
    assert got.option_close is bad and got.option_settlement == 5.15


def test_a_contract_nse_did_not_list_has_no_desk_inputs(run):
    thursday = dt.date(2026, 11, 26)
    got = run(contracts={key(expiry=thursday): "0.5"}, rows=[bhav()])[key(expiry=thursday)]
    for value in (got.option_close, got.option_settlement, got.forward_source):
        assert isinstance(value, NotComputable) and "not in the NSE bhavcopy" in value.reason


def test_a_traded_future_sets_the_forward(run):
    rows = [bhav(), bhav(instrument=Instrument.FUT, close=101.90, volume=40)]
    got = run(contracts={key(): "0.5"}, rows=rows)[key()]
    assert got.forward_source is ForwardSource.FUTURE and got.futures_close == 101.90


def test_no_future_for_the_expiry_means_carry(run):
    other_expiry = dt.date(2026, 12, 29)
    rows = [bhav(), bhav(instrument=Instrument.FUT, expiry=other_expiry)]
    got = run(contracts={key(): "0.5"}, rows=rows)[key()]
    assert got.forward_source is ForwardSource.CARRY_NO_FUTURE and got.futures_close is None


def test_an_untraded_future_does_not_set_the_forward(run):
    """Its close is NSE's theoretical price, as with an untraded option (#024 item 9)."""
    rows = [bhav(), bhav(instrument=Instrument.FUT, close=101.90, volume=0)]
    got = run(contracts={key(): "0.5"}, rows=rows)[key()]
    assert got.forward_source is ForwardSource.CARRY_FUTURE_UNTRADED and got.futures_close is None


@pytest.mark.parametrize("field", ["close", "volume"])
def test_a_traded_future_with_an_unreadable_cell_is_not_computable(run, field):
    bad = NotComputable(f"FO bhavcopy {field}: blank", detail="line 9")
    over = {"close": dict(close=bad, volume=40), "volume": dict(close=101.9, volume=bad)}[field]
    rows = [bhav(), bhav(instrument=Instrument.FUT, **over)]
    got = run(contracts={key(): "0.5"}, rows=rows)[key()]
    assert got.forward_source is bad and got.futures_close is None


def test_a_futures_contract_has_no_option_inputs(run):
    k = key(instrument=Instrument.FUT)
    got = run(contracts={k: "1.00000000"}, rows=[bhav(instrument=Instrument.FUT)])[k]
    assert got.nse_factor == 1.0
    assert (got.option_close, got.option_settlement, got.forward_source, got.futures_close) == (
        None, None, None, None)
    assert got.group is Group.STOCK


@pytest.mark.parametrize("what", ["contract_delta", "fovolt_day", "bhav", "cm"])
def test_a_file_from_the_wrong_day_is_refused(run, what):
    wrong = dt.date(2026, 10, 30)
    kw = dict(contracts={key(): "0.5"}, rows=[bhav()])
    if what == "contract_delta":
        kw["cd_day"] = wrong
    elif what == "fovolt_day":
        kw["today"] = {"ALPHA": vol(day=wrong)}
    elif what == "bhav":
        kw["rows"] = [bhav(day=wrong)]
    else:
        kw["cm"] = {"ALPHA": CmRow(wrong, "ALPHA", 101.25, "INE000A01010")}
    with pytest.raises(ValueError, match="2026-10-30"):
        run(**kw)


# ---------------------------------------------------------------------------
# load_day: the files by NSE's names
# ---------------------------------------------------------------------------

def test_load_day_names_the_first_missing_file(tmp_path):
    with pytest.raises(ValueError, match="Contract_Delta_03112026.csv"):
        load_day(D, data_dir=tmp_path)


def _need(*names):
    missing = [n for n in names if not (DATA / n).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")


_REAL = {
    dt.date(2026, 10, 30): ("Contract_Delta_30102026.csv", "BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip",
                            "FOVOLT_30102026.csv", "FOVOLT_29102026.csv",
                            "BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip"),
    dt.date(2026, 11, 3): ("Contract_Delta_03112026.csv", "BhavCopy_NSE_FO_0_0_0_20261103_F_0000.csv.zip",
                           "FOVOLT_03112026.csv", "FOVOLT_02112026.csv"),
}


@pytest.fixture(scope="module")
def real_days():
    for names in _REAL.values():
        _need(*names)
    return {day: load_day(day, data_dir=DATA) for day in _REAL}


@pytest.mark.parametrize("day", list(_REAL))
def test_the_real_days_build_one_input_per_contract(real_days, day):
    inputs = real_days[day]
    factors = load_delta_factors(DATA / _REAL[day][0])
    assert len(inputs) == len(factors)
    assert {i.key for i in inputs} == {k for k, _ in factors.items()}
    assert not [i for i in inputs if isinstance(i.group, NotComputable)]
    bse = {i.symbol for i in inputs if i.group is Group.BSE_INDEX}
    assert bse == {"BANKEX", "FOCIT", "SENSEX", "SENSEX50", "SX40"}


@pytest.mark.parametrize("day, untraded", [(dt.date(2026, 10, 30), 5), (dt.date(2026, 11, 3), 1)])
def test_the_real_days_tag_the_untraded_futures(real_days, day, untraded):
    traded = [i for i in real_days[day] if type(i.option_close) is float]
    assert sum(1 for i in traded if i.forward_source is ForwardSource.CARRY_FUTURE_UNTRADED) == untraded


def test_only_30_oct_offers_the_cm_close(real_days):
    stocks_30 = [i for i in real_days[dt.date(2026, 10, 30)] if i.group is Group.STOCK]
    stocks_03 = [i for i in real_days[dt.date(2026, 11, 3)] if i.group is Group.STOCK]
    assert all("cm_close" in i.spots for i in stocks_30)
    assert not any("cm_close" in i.spots for i in stocks_03)


@pytest.mark.parametrize("day", list(_REAL))
def test_on_the_real_days_fovolt_a_equals_undrlygpric_for_every_stock(real_days, day):
    """#024's 15 Nov evidence, pinned: the first two stock spot candidates are one number."""
    pairs = [(i.spots["fovolt_a"], i.spots["undrlyg_pric"]) for i in real_days[day]
             if i.group is Group.STOCK]
    both = [(a, u) for a, u in pairs if type(a) is float and type(u) is float]
    assert len(both) == len(pairs) > 0
    assert all(a == u for a, u in both)


@pytest.mark.parametrize("day", list(_REAL))
def test_on_the_real_days_the_vol_is_that_days_fovolt(real_days, day):
    """contract_delta_file_vol_day is "trade_date" (observed 16 Nov 2026, #024)."""
    from sentinel.parsers import parse_fovolt
    fovolt = parse_fovolt(DATA / _REAL[day][2])
    inputs = real_days[day]
    assert all(i.vol_n == fovolt[i.symbol].applicable_vol and i.vol_f == fovolt[i.symbol].underlying_vol
               for i in inputs)


def test_load_day_does_not_need_the_previous_days_fovolt(tmp_path):
    """With the trade date's vol, T-1's FOVOLT is not read, so its absence is not an error."""
    import shutil
    names = _REAL[dt.date(2026, 11, 3)]
    _need(*names)
    for name in (names[0], names[1], names[2]):               # not FOVOLT_02112026.csv
        shutil.copy(DATA / name, tmp_path / name)
    inputs = load_day(dt.date(2026, 11, 3), data_dir=tmp_path)
    assert len(inputs) == len(load_delta_factors(DATA / names[0]))


@pytest.mark.parametrize("day, listed", [(dt.date(2026, 10, 30), 27_920),
                                         (dt.date(2026, 11, 3), 29_383)])
def test_on_the_real_days_the_listing_splits_the_stock_options(real_days, day, listed):
    """#024 item 11: two thirds of the stock options are not in the bhavcopy. Those on expiries
    the bhavcopy does not list for their symbol all fall on a Thursday, probably BSE's
    (unverified). The weekday is checked here, never used to tag."""
    from sentinel.parsers import parse_fo_bhavcopy
    bhav_rows = parse_fo_bhavcopy(DATA / _REAL[day][1])
    opts = [i for i in real_days[day]
            if i.group is Group.STOCK and i.instrument is not Instrument.FUT]
    assert sum(1 for i in opts if i.listing is Listing.NSE_LISTED) == listed
    assert all((i.listing is Listing.NSE_LISTED) == (i.key in bhav_rows) for i in opts)
    other = [i for i in opts if i.listing is Listing.OTHER_EXPIRY]
    assert other and {i.expiry.weekday() for i in other} == {3}
    assert all(i.listing is Listing.OTHER_EXPIRY
               for i in real_days[day] if i.group is Group.BSE_INDEX)
