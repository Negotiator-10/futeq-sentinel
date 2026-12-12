"""The delta harness's readers: FOVOLT, the F&O bhavcopy and the CM bhavcopy (DECISIONS.md #024).

Two kinds of trouble, kept apart:
  * the file cannot be trusted (a missing column, a second date, a repeated contract, an
    instrument type no one has seen): ValueError, and nothing is read;
  * one cell is unusable (blank, not a number, NaN, zero): that value becomes NotComputable, the
    rest of the row and the file still read, and the delta functions never see it.

A NotComputable's `reason` names the file and column and nothing else, so the scorer can group
by it; the line and the raw text go in `detail`.

Every fixture is synthetic, written into tmp_path: made-up symbols and numbers under NSE's real
header lines. The tests at the end read the real files in data/ and skip without them.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.book import BookError, Instrument, load_delta_factors
from sentinel.delta_types import NotComputable, Underlying
from sentinel.parsers import (
    closes_by_isin, parse_cm_bhavcopy, parse_fo_bhavcopy, parse_fovolt, parse_mwpl_file,
)

DATA = Path(__file__).resolve().parents[1] / "data"

# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

# NSE's FOVOLT header, word for word, including the space after each comma.
FOVOLT_HEADER = [
    "Date", "Symbol", "Underlying Close Price (A)", "Underlying Previous Day Close Price (B)",
    "Underlying Log Returns (C) = LN(A/B)", "Previous Day Underlying Volatility (D)",
    "Current Day Underlying Daily Volatility (E) = Sqrt (0.995*D*D + 0.005* C*C)",
    "Underlying Annualised Volatility (F) = E*sqrt(365)", "Futures Close Price (G)",
    "Futures Previous Day Close Price (H)", "Futures Log Returns (I) = LN(G/H)",
    "Previous Day Futures Volatility (J)",
    "Current Day Futures Daily Volatility (K) = Sqrt (0.995*J*J + 0.005* I*I)",
    "Futures Annualised Volatility (L) = K*sqrt(365)", "Applicable Daily Volatility (M) = Max (E or K)",
    "Applicable Annualised Volatility (N) = Max (F or L)",
]
_A, _F, _N = 2, 7, 15


def fovolt_row(symbol="ALPHA", date="03-Nov-26", a="100", f="  0.30000000", n="  0.32000000"):
    cells = [date, symbol] + ["  0.01000000"] * 14
    cells[_A], cells[_F], cells[_N] = a, f, n
    return cells


def write_fovolt(tmp_path, rows, *, name="FOVOLT_03112026.csv", header=None):
    path = tmp_path / name
    lines = [", ".join(header or FOVOLT_HEADER)] + [",".join(r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


BHAV_HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,"
    "FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,"
    "PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,"
    "TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
).split(",")

FO_NAME = "BhavCopy_NSE_FO_0_0_0_20261103_F_0000.csv.zip"
CM_NAME = "BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip"


def fo_row(**over):
    row = dict.fromkeys(BHAV_HEADER, "")
    row.update(TradDt="2026-11-03", BizDt="2026-11-03", Sgmt="FO", Src="NSE", FinInstrmTp="STO",
               TckrSymb="ALPHA", XpryDt="2026-11-24", FininstrmActlXpryDt="2026-11-24",
               StrkPric="100.00", OptnTp="CE", ClsPric="5.10", UndrlygPric="101.20",
               SttlmPric="5.15", TtlTradgVol="12", SsnId="F1")
    row.update(over)
    return row


def a_future(**over):
    base = dict(FinInstrmTp="STF", StrkPric="", OptnTp="", ClsPric="101.90", SttlmPric="101.90")
    base.update(over)
    return fo_row(**base)


def cm_row(**over):
    row = dict.fromkeys(BHAV_HEADER, "")
    row.update(TradDt="2026-10-30", BizDt="2026-10-30", Sgmt="CM", Src="NSE", FinInstrmTp="STK",
               TckrSymb="ALPHA", SctySrs="EQ", ClsPric="101.25", SsnId="F1")
    row.update(over)
    if "ISIN" not in over:      # one synthetic ISIN per symbol, from the INE000 block (#033)
        row["ISIN"] = f"INE000{row['TckrSymb'][:1]}01010"
    return row


def _csv_text(rows, header=BHAV_HEADER):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=header, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def write_bhav(tmp_path, rows, *, name=FO_NAME, header=BHAV_HEADER, members=None):
    """A zip holding one CSV named as NSE names it, or a plain CSV when `name` ends in .csv."""
    path = tmp_path / name
    text = _csv_text(rows, header)
    if name.endswith(".zip"):
        with zipfile.ZipFile(path, "w") as z:
            for member in (members if members is not None else [name[:-4]]):
                z.writestr(member, text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


# Bad cells, and the words the reason must carry. "0" and "-1" are numbers but not prices.
# "1_000" is here because Python's float() reads it as 1000.0 without complaint.
BAD_PRICES = [
    ("", "blank"), ("   ", "blank"), ("abc", "not a number"), ("1_000", "not a number"),
    ("nan", "not a finite number"),
    ("inf", "not a finite number"), ("-inf", "not a finite number"), ("0", "not above zero"),
    ("-1.5", "not above zero"),
]


# ---------------------------------------------------------------------------
# NotComputable: a reason to group by, a detail to read
# ---------------------------------------------------------------------------

def test_not_computable_keeps_reason_and_detail_apart():
    e = NotComputable("FO bhavcopy ClsPric: blank", detail="file.csv line 7: ''")
    assert e.reason == "FO bhavcopy ClsPric: blank"
    assert e.detail == "file.csv line 7: ''"
    assert str(e) == "FO bhavcopy ClsPric: blank"


def test_not_computable_detail_is_optional():
    assert NotComputable("no traded price").detail is None


# ---------------------------------------------------------------------------
# FOVOLT
# ---------------------------------------------------------------------------

def test_fovolt_reads_a_clean_file(tmp_path):
    path = write_fovolt(tmp_path, [fovolt_row("ALPHA", a="100", f="  0.30000000", n="  0.32000000"),
                                   fovolt_row("IDXA", a="25010.5", f="  0.11", n="  0.12")])
    rows = parse_fovolt(path)
    assert set(rows) == {"ALPHA", "IDXA"}
    alpha = rows["ALPHA"]
    assert alpha.trade_date == dt.date(2026, 11, 3)
    assert (alpha.close, alpha.underlying_vol, alpha.applicable_vol) == (100.0, 0.30, 0.32)
    assert type(alpha.close) is float
    assert rows["IDXA"].close == 25010.5


def test_fovolt_symbols_are_stripped_and_upper_cased(tmp_path):
    rows = parse_fovolt(write_fovolt(tmp_path, [fovolt_row(" alpha ")]))
    assert set(rows) == {"ALPHA"}
    assert rows["ALPHA"].symbol == "ALPHA"


@pytest.mark.parametrize("column, index, field", [
    ("A", _A, "close"), ("F", _F, "underlying_vol"), ("N", _N, "applicable_vol")])
@pytest.mark.parametrize("text, words", BAD_PRICES)
def test_a_bad_fovolt_cell_is_not_computable_and_the_rest_still_reads(
        tmp_path, column, index, field, text, words):
    cells = fovolt_row()
    cells[index] = text
    row = parse_fovolt(write_fovolt(tmp_path, [cells, fovolt_row("BETA")]))["ALPHA"]
    value = getattr(row, field)
    assert isinstance(value, NotComputable)
    assert f"column {column}" in value.reason and words in value.reason
    others = {"close", "underlying_vol", "applicable_vol"} - {field}
    assert all(type(getattr(row, other)) is float for other in others)


def test_a_fovolt_reason_is_the_same_on_every_line_so_it_groups(tmp_path):
    first, second = fovolt_row("ALPHA"), fovolt_row("BETA")
    first[_N] = second[_N] = "abc"
    rows = parse_fovolt(write_fovolt(tmp_path, [first, second]))
    a, b = rows["ALPHA"].applicable_vol, rows["BETA"].applicable_vol
    assert a.reason == b.reason
    assert a.detail != b.detail
    assert "line 2" in a.detail and "'abc'" in a.detail and "line 3" in b.detail


def test_fovolt_refuses_a_missing_column(tmp_path):
    header = FOVOLT_HEADER[:-1]
    rows = [fovolt_row()[:-1]]
    with pytest.raises(ValueError, match=r"\(N\)"):
        parse_fovolt(write_fovolt(tmp_path, rows, header=header))


def test_fovolt_refuses_column_letters_out_of_order(tmp_path):
    header = list(FOVOLT_HEADER)
    header[_F], header[_F + 1] = header[_F + 1], header[_F]
    with pytest.raises(ValueError, match="column letters"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row()], header=header))


def test_fovolt_refuses_a_column_whose_name_has_changed(tmp_path):
    header = list(FOVOLT_HEADER)
    header[_N] = "Applicable Daily Volatility (N) = Max (F or L)"
    with pytest.raises(ValueError, match="Applicable Annualised Volatility"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row()], header=header))


def test_fovolt_refuses_a_second_date(tmp_path):
    with pytest.raises(ValueError, match="more than one trade date"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row("ALPHA"), fovolt_row("BETA", date="02-Nov-26")]))


def test_fovolt_refuses_a_date_that_is_not_the_filenames(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row(date="02-Nov-26")]))


def test_fovolt_refuses_a_name_with_no_date(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row()], name="vols.csv"))


def test_fovolt_refuses_an_unreadable_date(tmp_path):
    with pytest.raises(ValueError, match="date"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row(date="2026-11-03")]))


def test_fovolt_refuses_a_repeated_symbol(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row("ALPHA"), fovolt_row("ALPHA")]))


def test_fovolt_refuses_a_blank_symbol(tmp_path):
    with pytest.raises(ValueError, match="no symbol"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row("  ")]))


def test_fovolt_refuses_a_row_of_the_wrong_length(tmp_path):
    with pytest.raises(ValueError, match="cells"):
        parse_fovolt(write_fovolt(tmp_path, [fovolt_row()[:-2]]))


def test_fovolt_refuses_a_file_with_no_rows(tmp_path):
    with pytest.raises(ValueError, match="no rows"):
        parse_fovolt(write_fovolt(tmp_path, []))


def test_fovolt_skips_a_trailing_blank_line(tmp_path):
    path = write_fovolt(tmp_path, [fovolt_row()])
    path.write_text(path.read_text(encoding="utf-8") + "\n,,\n", encoding="utf-8")
    assert set(parse_fovolt(path)) == {"ALPHA"}


# ---------------------------------------------------------------------------
# F&O bhavcopy
# ---------------------------------------------------------------------------

def test_fo_reads_options_and_futures_on_stocks_and_indices(tmp_path):
    rows = [
        fo_row(OptnTp="CE"),
        fo_row(OptnTp="PE", ClsPric="3.40", SttlmPric="3.45", TtlTradgVol="0"),
        a_future(),
        fo_row(FinInstrmTp="IDO", TckrSymb="IDXA", StrkPric="25000.00", OptnTp="CE",
               UndrlygPric="25010.50", ClsPric="120.00", SttlmPric="120.00"),
        fo_row(FinInstrmTp="IDF", TckrSymb="IDXA", StrkPric="", OptnTp="", UndrlygPric="25010.50",
               ClsPric="25060.00", SttlmPric="25060.00"),
    ]
    got = parse_fo_bhavcopy(write_bhav(tmp_path, rows))
    expiry = dt.date(2026, 11, 24)
    ce = got[("ALPHA", Instrument.CE, expiry, Decimal("100"))]
    assert ce.trade_date == dt.date(2026, 11, 3)
    assert ce.underlying is Underlying.STOCK
    assert (ce.close, ce.settlement, ce.underlying_price, ce.volume) == (5.10, 5.15, 101.20, 12)
    assert type(ce.volume) is int
    assert got[("ALPHA", Instrument.PE, expiry, Decimal("100"))].volume == 0
    assert got[("ALPHA", Instrument.FUT, expiry, Decimal(0))].close == 101.90
    assert got[("IDXA", Instrument.CE, expiry, Decimal("25000"))].underlying is Underlying.INDEX
    fut = got[("IDXA", Instrument.FUT, expiry, Decimal(0))]
    assert fut.underlying is Underlying.INDEX
    assert len(got) == 5


def test_the_key_is_the_row_key(tmp_path):
    got = parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()]))
    ((key, row),) = got.items()
    assert key == row.key == ("ALPHA", Instrument.CE, dt.date(2026, 11, 24), Decimal("100"))
    assert isinstance(key[3], Decimal)


@pytest.mark.parametrize("strike", ["", "0", "0.00"])
def test_a_futures_key_has_strike_zero(tmp_path, strike):
    got = parse_fo_bhavcopy(write_bhav(tmp_path, [a_future(StrkPric=strike)]))
    ((key, _),) = got.items()
    assert key[1] is Instrument.FUT and key[3] == Decimal(0)


def test_a_future_with_a_strike_is_refused(tmp_path):
    with pytest.raises(ValueError, match="future with a strike"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [a_future(StrkPric="100.00")]))


@pytest.mark.parametrize("strike", ["", "0", "abc"])
def test_an_option_without_a_usable_strike_is_refused(tmp_path, strike):
    with pytest.raises(ValueError, match="strike"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(StrkPric=strike)]))


@pytest.mark.parametrize("option_type", ["", "XX", "FF"])
def test_an_option_with_a_bad_option_type_is_refused(tmp_path, option_type):
    with pytest.raises(ValueError, match="option type"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(OptnTp=option_type)]))


def test_a_future_with_an_option_type_is_refused(tmp_path):
    with pytest.raises(ValueError, match="option type"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [a_future(OptnTp="CE")]))


@pytest.mark.parametrize("kind", ["FUTCOM", "", "sto"])
def test_an_unknown_instrument_type_is_refused(tmp_path, kind):
    with pytest.raises(ValueError, match="instrument type"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(FinInstrmTp=kind)]))


@pytest.mark.parametrize("over", [dict(Sgmt="CM"), dict(Src="BSE")])
def test_fo_refuses_a_row_not_from_nse_fo(tmp_path, over):
    with pytest.raises(ValueError, match="expected FO from NSE"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(**over)]))


def test_fo_refuses_a_missing_column(tmp_path):
    header = [c for c in BHAV_HEADER if c != "UndrlygPric"]
    with pytest.raises(ValueError, match="missing column.*UndrlygPric"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()], header=header))


def test_fo_refuses_a_second_trade_date(tmp_path):
    rows = [fo_row(), fo_row(OptnTp="PE", TradDt="2026-11-02")]
    with pytest.raises(ValueError, match="more than one trade date"):
        parse_fo_bhavcopy(write_bhav(tmp_path, rows))


def test_fo_refuses_a_date_that_is_not_the_filenames(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(TradDt="2026-11-02")]))


def test_fo_refuses_a_name_with_no_date(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()], name="fo.csv.zip"))


def test_fo_refuses_a_cm_bhavcopy_name(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()],
                                     name="BhavCopy_NSE_CM_0_0_0_20261103_F_0000.csv.zip"))


def test_fo_refuses_a_repeated_contract(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(), fo_row(ClsPric="6.00")]))


def test_a_strike_written_two_ways_in_one_file_is_still_a_repeat(tmp_path):
    """100 and 100.00 are one contract. Read as two, one of them would shadow the other."""
    with pytest.raises(ValueError, match="twice"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(StrkPric="100"), fo_row(StrkPric="100.00")]))


@pytest.mark.parametrize("expiry", ["", "24-11-2026", "2026-11-31"])
def test_fo_refuses_an_unreadable_expiry(tmp_path, expiry):
    with pytest.raises(ValueError, match="date"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(XpryDt=expiry)]))


def test_fo_refuses_a_blank_symbol(tmp_path):
    with pytest.raises(ValueError, match="no symbol"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(TckrSymb=" ")]))


@pytest.mark.parametrize("column, field", [
    ("ClsPric", "close"), ("SttlmPric", "settlement"), ("UndrlygPric", "underlying_price")])
@pytest.mark.parametrize("text, words", BAD_PRICES)
def test_a_bad_fo_price_is_not_computable_and_the_rest_still_reads(
        tmp_path, column, field, text, words):
    got = parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(**{column: text}), a_future()]))
    row = got[("ALPHA", Instrument.CE, dt.date(2026, 11, 24), Decimal("100"))]
    value = getattr(row, field)
    assert isinstance(value, NotComputable)
    assert column in value.reason and words in value.reason
    others = {"close", "settlement", "underlying_price"} - {field}
    assert all(type(getattr(row, other)) is float for other in others)
    assert row.volume == 12


@pytest.mark.parametrize("text, words", [
    ("", "blank"), ("abc", "not a number"), ("1_000", "not a number"),
    ("nan", "not a finite number"), ("12.5", "not a whole number"), ("-3", "below zero")])
def test_a_bad_volume_is_not_computable(tmp_path, text, words):
    row = next(iter(parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(TtlTradgVol=text)])).values()))
    assert isinstance(row.volume, NotComputable)
    assert "TtlTradgVol" in row.volume.reason and words in row.volume.reason
    assert row.close == 5.10


@pytest.mark.parametrize("text, value", [("0", 0), ("12", 12), ("12.00", 12), (" 7 ", 7)])
def test_a_whole_volume_is_kept_including_zero(tmp_path, text, value):
    row = next(iter(parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(TtlTradgVol=text)])).values()))
    assert row.volume == value and type(row.volume) is int


@pytest.mark.parametrize("text, words", [
    ("", "blank"), ("abc", "not a number"), ("1_000", "not a number"),
    ("nan", "not a finite number"), ("12.5", "not a whole number"), ("-3", "below zero")])
def test_a_bad_open_interest_is_not_computable(tmp_path, text, words):
    """#026: OpnIntrst is a share count, so the same whole-number rule as the volume."""
    row = next(iter(parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(OpnIntrst=text)])).values()))
    assert isinstance(row.open_interest, NotComputable)
    assert "OpnIntrst" in row.open_interest.reason and words in row.open_interest.reason
    assert row.volume == 12 and row.close == 5.10


@pytest.mark.parametrize("text, value", [("0", 0), ("31100", 31100), ("31100.00", 31100),
                                         (" 7 ", 7)])
def test_a_whole_open_interest_is_kept_including_zero(tmp_path, text, value):
    row = next(iter(parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(OpnIntrst=text)])).values()))
    assert row.open_interest == value and type(row.open_interest) is int


def test_a_bhavcopy_without_an_open_interest_column_is_refused(tmp_path):
    header = [h for h in BHAV_HEADER if h != "OpnIntrst"]
    with pytest.raises(ValueError, match="OpnIntrst"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()], header=header))


def test_a_fo_reason_is_the_same_on_every_line_so_it_groups(tmp_path):
    got = parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(ClsPric=""), fo_row(OptnTp="PE", ClsPric="")]))
    a, b = (row.close for row in got.values())
    assert a.reason == b.reason and a.detail != b.detail


def test_fo_reads_a_plain_csv_as_well_as_a_zip(tmp_path):
    path = write_bhav(tmp_path, [fo_row()], name=FO_NAME[:-4])
    assert len(parse_fo_bhavcopy(path)) == 1


@pytest.mark.parametrize("members", [[], ["a.csv", "b.csv"]])
def test_a_zip_must_hold_exactly_one_csv(tmp_path, members):
    with pytest.raises(ValueError, match="exactly one CSV"):
        parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row()], members=members))


def test_fo_refuses_a_file_with_no_rows(tmp_path):
    with pytest.raises(ValueError, match="no rows"):
        parse_fo_bhavcopy(write_bhav(tmp_path, []))


# ---------------------------------------------------------------------------
# CM bhavcopy
# ---------------------------------------------------------------------------

def test_cm_reads_eq_closes(tmp_path):
    got = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(), cm_row(TckrSymb="BETA", ClsPric="55.05")],
                                       name=CM_NAME))
    assert set(got) == {"ALPHA", "BETA"}
    assert got["ALPHA"].close == 101.25 and got["ALPHA"].trade_date == dt.date(2026, 10, 30)


@pytest.mark.parametrize("order", ["block_first", "eq_first"])
def test_cm_uses_the_eq_series_only(tmp_path, order):
    eq, block = cm_row(), cm_row(SctySrs="BL", ClsPric="99.00")
    rows = [block, eq] if order == "block_first" else [eq, block]
    got = parse_cm_bhavcopy(write_bhav(tmp_path, rows + [cm_row(TckrSymb="GOLDX", SctySrs="GB")],
                                       name=CM_NAME))
    assert set(got) == {"ALPHA"} and got["ALPHA"].close == 101.25


def test_cm_refuses_a_second_eq_row(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(), cm_row(ClsPric="101.30")], name=CM_NAME))


@pytest.mark.parametrize("text, words", BAD_PRICES)
def test_a_bad_cm_close_is_not_computable(tmp_path, text, words):
    got = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(ClsPric=text)], name=CM_NAME))
    value = got["ALPHA"].close
    assert isinstance(value, NotComputable)
    assert "ClsPric" in value.reason and words in value.reason


def test_cm_refuses_a_date_that_is_not_the_filenames(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(TradDt="2026-10-29")], name=CM_NAME))


def test_cm_refuses_an_fo_bhavcopy_name(tmp_path):
    with pytest.raises(ValueError, match="filename"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row()], name="BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip"))


@pytest.mark.parametrize("over", [dict(Sgmt="FO"), dict(Src="BSE")])
def test_cm_refuses_a_row_not_from_nse_cm(tmp_path, over):
    with pytest.raises(ValueError, match="expected CM from NSE"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(**over)], name=CM_NAME))


def test_cm_refuses_a_missing_column(tmp_path):
    header = [c for c in BHAV_HEADER if c != "SctySrs"]
    with pytest.raises(ValueError, match="missing column.*SctySrs"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row()], header=header, name=CM_NAME))


def test_cm_refuses_a_file_with_no_eq_rows(tmp_path):
    with pytest.raises(ValueError, match="no EQ rows"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(SctySrs="BL")], name=CM_NAME))


# -- the ISIN, so the penalty's close joins row 7 on ISIN, never on a symbol (#033 plumbing) ---

def test_cm_keeps_each_eq_rows_isin(tmp_path):
    got = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(), cm_row(TckrSymb="BETA", ClsPric="55.05")],
                                       name=CM_NAME))
    assert (got["ALPHA"].isin, got["BETA"].isin) == ("INE000A01010", "INE000B01010")


@pytest.mark.parametrize("isin", ["", "   "])
def test_cm_refuses_an_eq_row_with_no_isin(tmp_path, isin):
    with pytest.raises(ValueError, match="no ISIN"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(ISIN=isin)], name=CM_NAME))


def test_cm_does_not_need_an_isin_on_a_non_eq_row(tmp_path):
    got = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(), cm_row(TckrSymb="GOLDX", SctySrs="GB", ISIN="")],
                                       name=CM_NAME))
    assert set(got) == {"ALPHA"}


def test_cm_refuses_one_isin_on_two_eq_symbols(tmp_path):
    rows = [cm_row(), cm_row(TckrSymb="BETA", ISIN="INE000A01010")]
    with pytest.raises(ValueError, match="INE000A01010.*ALPHA.*BETA|INE000A01010.*BETA.*ALPHA"):
        parse_cm_bhavcopy(write_bhav(tmp_path, rows, name=CM_NAME))


def test_cm_refuses_a_missing_isin_column(tmp_path):
    header = [c for c in BHAV_HEADER if c != "ISIN"]
    with pytest.raises(ValueError, match="missing column.*ISIN"):
        parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row()], header=header, name=CM_NAME))


@pytest.mark.parametrize("text, exact", [("530.20", "530.2"), ("1264.05", "1264.05"), ("154.33", "154.33"),
                                         ("2334.7", "2334.7"), ("0.05", "0.05"), ("98765.43", "98765.43")])
def test_closes_by_isin_gives_the_close_as_written_as_a_decimal(tmp_path, text, exact):
    rows = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(ClsPric=text)], name=CM_NAME))
    closes = closes_by_isin(rows)
    assert closes == {"INE000A01010": Decimal(exact)}
    assert isinstance(closes["INE000A01010"], Decimal)


def test_closes_by_isin_keeps_a_not_computable_close(tmp_path):
    rows = parse_cm_bhavcopy(write_bhav(tmp_path, [cm_row(ClsPric="")], name=CM_NAME))
    value = closes_by_isin(rows)["INE000A01010"]
    assert isinstance(value, NotComputable) and "blank" in value.reason


# ---------------------------------------------------------------------------
# The join to Contract_Delta: no contract may drop out over how a strike is written
# ---------------------------------------------------------------------------

def _contract_delta(tmp_path, lines):
    path = tmp_path / "Contract_Delta_03112026.csv"
    path.write_text("Date,Symbol,Expiry day,Strike Price,Option Type,Delta Factor\n"
                    + "\n".join(lines) + "\n", encoding="utf-8")
    return load_delta_factors(path)


@pytest.mark.parametrize("delta_strike, bhav_strike", [
    ("100", "100.00"), ("1520.5", "1520.50"), ("127.5", "127.50"), ("100.00", "100"),
    ("0.05", "0.0500")])
def test_a_strike_written_differently_in_the_two_files_still_joins(tmp_path, delta_strike, bhav_strike):
    factors = _contract_delta(tmp_path, [
        f"03-11-2026,ALPHA,24-11-2026,{delta_strike},CE,0.51234567",
        "03-11-2026,ALPHA,24-11-2026,0,FF,1.00000000"])
    got = parse_fo_bhavcopy(write_bhav(tmp_path, [fo_row(StrkPric=bhav_strike), a_future()]))
    looked_up = {key: factors.factor(*key) for key in got}
    assert looked_up == {
        ("ALPHA", Instrument.CE, dt.date(2026, 11, 24), Decimal(bhav_strike)): Decimal("0.51234567"),
        ("ALPHA", Instrument.FUT, dt.date(2026, 11, 24), Decimal(0)): Decimal("1.00000000"),
    }


# ---------------------------------------------------------------------------
# The real files (skipped without data/)
# ---------------------------------------------------------------------------

def _need(*names):
    missing = [n for n in names if not (DATA / n).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")
    return [DATA / n for n in names]


@pytest.mark.parametrize("name, day", [
    ("FOVOLT_29102026.csv", dt.date(2026, 10, 29)), ("FOVOLT_30102026.csv", dt.date(2026, 10, 30)),
    ("FOVOLT_02112026.csv", dt.date(2026, 11, 2)), ("FOVOLT_03112026.csv", dt.date(2026, 11, 3))])
def test_the_real_fovolt_files_read_whole(name, day):
    (path,) = _need(name)
    rows = parse_fovolt(path)
    assert len(rows) == 229
    assert {r.trade_date for r in rows.values()} == {day}
    assert not [r for r in rows.values()
                if any(isinstance(v, NotComputable) for v in (r.close, r.underlying_vol, r.applicable_vol))]


@pytest.mark.parametrize("ymd, dmy, same_day", [
    ("20261030", "30102026", 0), ("20261103", "03112026", 246)])
def test_every_real_bhavcopy_contract_is_in_that_days_contract_delta_but_its_own_expiries(
        ymd, dmy, same_day):
    """The join loses nothing except what #024 found NSE leaves out: contracts expiring on the
    file's own date. On 3 Nov those are 246 NIFTY options, and they are exactly the misses."""
    bhav, delta = _need(f"BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip", f"Contract_Delta_{dmy}.csv")
    rows = parse_fo_bhavcopy(bhav)
    factors = load_delta_factors(delta)
    unmatched = set()
    for key in rows:
        try:
            factors.factor(*key)
        except BookError:
            unmatched.add(key)
    expiring_today = {key for key, row in rows.items() if row.expiry == row.trade_date}
    assert len(rows) > 30_000
    assert len(expiring_today) == same_day
    assert unmatched == expiring_today


def test_the_real_cm_bhavcopy_has_an_eq_close_for_every_fo_stock():
    fo, cm = _need("BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip", CM_NAME)
    stocks = {r.symbol for r in parse_fo_bhavcopy(fo).values() if r.underlying is Underlying.STOCK}
    closes = parse_cm_bhavcopy(cm)
    assert len(stocks) == 218
    assert stocks <= set(closes)
    assert all(type(closes[s].close) is float for s in stocks)


@pytest.mark.parametrize("ymd, dmy, equal, larger", [
    ("20261030", "30102026", 204, 14), ("20261103", "03112026", 200, 18)])
def test_real_combineoi_open_interest_is_nse_stock_futures_and_options_or_slightly_more(
        ymd, dmy, equal, larger):
    """#026 evidence: combineoi's Open Interest is the bhavcopy's stock futures plus stock
    options OpnIntrst on most stocks, and larger, never smaller, on the rest (by at most
    9.0e-5 of the stock's open interest, on 30 Oct). Futures alone match
    on none."""
    bhav, combineoi = _need(f"BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip", f"combineoi_{dmy}.zip")
    totals: dict[str, int] = {}
    futures: dict[str, int] = {}
    for row in parse_fo_bhavcopy(bhav).values():
        if row.underlying is not Underlying.STOCK:
            continue
        totals[row.symbol] = totals.get(row.symbol, 0) + row.open_interest
        if row.instrument is Instrument.FUT:
            futures[row.symbol] = futures.get(row.symbol, 0) + row.open_interest
    published = {r.symbol: r.notional_oi for r in parse_mwpl_file(combineoi)}
    assert set(published) == set(totals) and len(published) == 218
    gaps = {s: published[s] - totals[s] for s in published}
    assert sum(g == 0 for g in gaps.values()) == equal
    assert sum(g > 0 for g in gaps.values()) == larger
    assert all(g >= 0 for g in gaps.values())
    assert max(g / totals[s] for s, g in gaps.items()) < 9.0e-5
    assert gaps["YESBANK"] == 31_100
    assert not any(published[s] == futures.get(s, 0) for s in published)
