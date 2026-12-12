"""Parsers for NSE's daily files.

One function per file family. Each takes a path and returns a typed result; none of them
reach out to the network, so every one is testable from a fixture in `tests/fixtures/`.

A parser is the ONE place a file's quirks are handled. The ban list has a prose first line;
if three parts of the engine read that file directly, two of them will get it wrong. Here,
it is dealt with once and the rest of the engine never has to know.

File shapes and traps are documented in `docs/READING.md`.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import math
import re
import zipfile
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Mapping, Sequence

import pandas as pd

from sentinel.book import Instrument
from sentinel.delta_types import NotComputable, Underlying

__all__ = [
    "BanList", "CmRow", "FoBhavRow", "FovoltRow", "MwplRow", "as_dataframe", "closes_by_isin",
    "parse_ban_list",
    "parse_cm_bhavcopy", "parse_fo_bhavcopy", "parse_fovolt", "parse_mwpl_file",
]

#: The ban list's first line is prose, not a header row. Checked case-insensitively as a
#: substring, so punctuation and capitalisation can drift without breaking the parser, but a
#: file that is not a ban list at all is refused. See the docstring for why this is strict.
_BAN_LIST_HEADING = "securities in ban"

#: A date of the form 02-NOV-2026, found anywhere in the heading rather than at a fixed
#: offset, so that rewording the sentence around it does not break extraction.
_DATE_IN_HEADING = re.compile(r"\d{1,2}-[A-Za-z]{3}-\d{4}")


@dataclass(frozen=True)
class BanList:
    """What `parse_ban_list()` hands back.

    Frozen for the same reason `Threshold` is frozen in `rules.py`: nothing downstream
    should be able to add a scrip to the ban list.
    """

    trade_date: dt.date
    symbols: frozenset[str]


@dataclass(frozen=True)
class MwplRow:
    """One security's row from NSE's `combineoi` file, exactly as published.

    Nothing here is computed. Utilisation is `futeq_oi / mwpl` and the engine works that out
    for itself; see `parse_mwpl_file()` on why the division does not belong in a parser.

    `mwpl` and `notional_oi` are share counts and whole. `futeq_oi` is **not** - it is a sum
    of delta-weighted positions and deltas are `N(d1)`, so it arrives fractional
    (to eight decimal places in the file). Annotating it `int` would be a lie that a type checker believes.
    """

    trade_date: dt.date
    isin: str
    scrip_name: str
    symbol: str
    mwpl: int
    notional_oi: int
    #: Exactly as published, as a Decimal. A float loses it: on 7 Apr 2026 one scrip's exact
    #: headroom was a whole number, and the float came out 4e-9 below it, failing [0, 1).
    futeq_oi: Decimal

    #: True when NSE printed `No Fresh Positions` instead of a headroom figure.
    no_fresh_positions: bool

    #: NSE's own `0.95 * MWPL - FutEq OI`, truncated by NSE to whole shares, or None when the
    #: scrip is barred. Always None exactly when `no_fresh_positions` is True - the two fields
    #: are not independent, and `__post_init__` refuses any record where they disagree.
    #:
    #: It is None rather than a number for banned rows because the formula still yields a
    #: POSITIVE figure for them - a stock in ban can sit millions of shares under the 95% line
    #: and still be barred - so a number here would read as permission. NSE suppresses it for that
    #: reason and so does this record. Code that cannot add None cannot sum it by accident.
    headroom_shares: int | None

    def __post_init__(self) -> None:
        if self.no_fresh_positions != (self.headroom_shares is None):
            raise ValueError(
                f"{self.symbol} ({self.isin}) on {self.trade_date}: "
                f"no_fresh_positions={self.no_fresh_positions} but "
                f"headroom_shares={self.headroom_shares!r}. "
                f"Headroom must be None exactly when fresh positions are barred."
            )
        # Zero is legitimate and must stay allowed: ban entry is "exceeds 95%", so a scrip
        # sitting at exactly 95% is not barred and its headroom is exactly 0. `<= 0` would
        # read more naturally here and would be wrong.
        #
        # Negative is not legitimate, and this is a claim from the circular rather than an
        # observation: a scrip above 95% of MWPL enters the ban period, so NSE prints the
        # sentence for it, not a number. Any row carrying a number is therefore under 95% and
        # its headroom is non-negative by construction. Checked against all 216 printed
        # numbers on 30 Oct 2026: minimum 372,386, highest utilisation 85.98%. If this ever
        # fires, either NSE has a bug or my reading of the ban rule is wrong, and both are
        # things I need to be told rather than silently ingest.
        if self.headroom_shares is not None and self.headroom_shares < 0:
            raise ValueError(
                f"{self.symbol} ({self.isin}) on {self.trade_date}: "
                f"negative headroom {self.headroom_shares}. A scrip over 95% of MWPL should "
                f"carry 'No Fresh Positions', not a number."
            )
        # Bounds on the READING, not a computation. Checked against all 218 rows on
        # 30 Oct 2026: MWPL minimum 736,885 and FutEq OI minimum 91,328.72, so neither guard
        # comes near good data. Guarding mwpl here also means the engine's own
        # futeq_oi / mwpl can never divide by zero.
        if self.mwpl <= 0:
            raise ValueError(
                f"{self.symbol} ({self.isin}) on {self.trade_date}: MWPL is {self.mwpl}. "
                f"A scrip in F&O has a positive market-wide position limit."
            )
        if not isinstance(self.futeq_oi, Decimal):
            raise TypeError(
                f"{self.symbol} ({self.isin}) on {self.trade_date}: FutEq OI is a "
                f"{type(self.futeq_oi).__name__}, not a Decimal. Build it from the published "
                f"string - Decimal('1000000.8') - because a float has already lost the exact figure."
            )
        if self.futeq_oi < 0:
            raise ValueError(
                f"{self.symbol} ({self.isin}) on {self.trade_date}: FutEq OI is "
                f"{self.futeq_oi}. It is gross-added across UCCs, so it cannot be negative."
            )
        if not self.isin or self.isin.strip().upper() in {"NA", "NAN", "-"}:
            raise ValueError(
                f"{self.symbol} on {self.trade_date}: no ISIN. MWPL does not apply to "
                f"indices and DECISIONS.md #011 keys state on ISIN, so an index row is "
                f"refused rather than stored under a null key."
            )

def parse_ban_list(path: str | Path) -> BanList:
    """Read NSE's `fo_secban_<ddmmyyyy>.csv` and return the date and the banned symbols.

    This reads what NSE *says* is banned. It does not decide anything - that is
    `is_in_ban()`. The distinction matters because the engine computes ban status
    independently and the comparison between the two is the point of the project. This file
    has two jobs: it scores every ban forecast, and per `DECISIONS.md` #011 it seeds ban
    state on day one.

    **The date comes from the heading, not the filename.** It appears once, inside the prose
    line, as `02-NOV-2026`; the filename carries it too, as `02112026`. The heading wins
    because it is the exchange's own statement of which day the file describes, and because
    it survives the file being renamed, copied or saved from a browser. It is also present
    even on a day with no bans at all. Files genuinely disagree on dates - on 2 Nov 2026 the
    ban list was dated 2 Nov while `combineoi` was dated 30 Oct - so the caller must compare
    this date against the other file's rather than assume one date across all inputs.

    **An unrecognised heading is refused, not worked around.** The heading is verified before
    the date is extracted. This is deliberately strict: if NSE rewords the sentence, the
    parser stops and I fix it in a minute. The alternative - extracting any date-shaped text
    from any first line - would accept a file that is not a ban list, and per #011 Q4 the
    expensive error direction is concluding that nothing is banned. A loud stop beats a quiet
    wrong answer.

    **Strict by choice, in three places.** The heading must be recognisable, the serial
    numbers must run 1, 2, 3 without a gap, and no symbol may repeat. Each of those stops the
    parser on a format change that a lenient reader would shrug off. That is the right trade
    for this particular file: it is 62 bytes, it is the referee that scores every ban forecast
    the engine makes, and the cost of being wrong is reporting a banned scrip as free. A loud
    stop costs a minute. The serial check catches a row lost from the MIDDLE of the file; it
    cannot catch one lost from the END, because a truncated file still numbers consecutively.

    Raises:
        ValueError: the file is empty, its heading is not a ban-list heading, the heading
            carries no date, a row is not `serial,SYMBOL`, a serial is out of sequence, a
            symbol is blank, or a symbol repeats. An empty *ban list* - heading present, no
            rows - is a completely normal day and returns an empty `symbols`, never an error.

    Known limitation, and it cannot be fixed here. A download that received the heading and
    then died is byte-for-byte indistinguishable from a legitimate no-ban day: both are one
    valid line. The file carries no row count, length or checksum, so the information needed
    to tell them apart is not in the file. The downloader has to record it. Until then this
    parser can be fooled into reporting an empty ban list for a truncated file, which is the
    error direction #011 Q4 says must not happen. Tracked in the task list, kept in the private
    repository.
    """
    lines = Path(path).read_text(encoding="utf-8").splitlines()

    if not lines:
        raise ValueError(f"{path}: file is empty, so not even a heading was received")

    heading = lines[0]
    if _BAN_LIST_HEADING not in heading.lower():
        raise ValueError(
            f"{path}: first line is not a ban-list heading. Expected it to contain "
            f"{_BAN_LIST_HEADING!r}, got {heading!r}"
        )

    match = _DATE_IN_HEADING.search(heading)
    if match is None:
        raise ValueError(f"{path}: no date of the form DD-MON-YYYY in heading {heading!r}")
    trade_date = dt.datetime.strptime(match.group(), "%d-%b-%Y").date()

    symbols: list[str] = []
    expected_serial = 1

    # `start=2` so the number in an error message is the line in the FILE: row one of the
    # data is the file's second line.
    for line_no, row in enumerate(lines[1:], start=2):
        if row.strip() == "":
            continue  # carries no information: skip

        parts = row.split(",")
        if len(parts) != 2:
            raise ValueError(f"{path} line {line_no}: expected 'serial,SYMBOL', got {row!r}")

        serial_text, symbol = parts[0].strip(), parts[1].strip()

        if not serial_text.isdigit() or int(serial_text) != expected_serial:
            raise ValueError(
                f"{path} line {line_no}: expected serial {expected_serial}, "
                f"got {serial_text!r}"
            )
        if symbol == "":
            raise ValueError(
                f"{path} line {line_no}: serial present but symbol empty: {row!r}"
            )

        symbols.append(symbol)
        expected_serial += 1

    # Checked BEFORE the frozenset, because the conversion is lossy: frozenset(["SAIL",
    # "SAIL"]) is a one-element set, so a repeated symbol would vanish without an error and
    # a row would be lost without trace. Validate on the side that still has the information.
    if len(symbols) != len(set(symbols)):
        raise ValueError(f"{path}: duplicate symbol in ban list: {symbols}")

    return BanList(trade_date=trade_date, symbols=frozenset(symbols))


#: Exactly the eight columns NSE publishes in `combineoi`, in order, after stripping the space
#: that follows each comma in the header. Checked rather than assumed: a renamed or reordered
#: column means the format changed, and the 7 Dec 2026 cutover is a known date for that.
_MWPL_COLUMNS = (
    "Date",
    "ISIN",
    "Scrip Name",
    "NSE Symbol",
    "MWPL",
    "Open Interest",
    "Future Equivalent Open Interest",
    "Limit for Next Day",
)

#: What NSE prints in `Limit for Next Day` instead of a figure when a scrip is barred.
_NO_FRESH_POSITIONS = "No Fresh Positions"

#: The CSV inside `combineoi_<ddmmyyyy>.zip`. The archive also holds an XML copy of the same
#: records which is NOT well-formed - its element name is `<Future Equivalent Open Interest>`,
#: with spaces - so no conforming parser can read it. The CSV is the only usable member.
_MWPL_CSV_IN_ZIP = "combineoi_{stem}.csv"


def parse_mwpl_file(path: str | Path) -> tuple[MwplRow, ...]:
    """Read NSE's `combineoi` file and return one validated `MwplRow` per security.

    Accepts either the `.zip` NSE publishes or the `.csv` extracted from it. The archive's
    other member is a malformed XML copy, so the CSV is selected by name rather than by
    position.

    This is the file SEBI Master Circular cl 3.3.2.1.3 requires NSE to disseminate: ISIN,
    name, symbol, MWPL in shares and OI in shares, per security, by 6:30 PM. It covers single
    stocks only - 218 of them on 30 Oct 2026 - because MWPL does not apply to indices, which
    are governed by the index position limits of `SPEC.md` row 13 instead. An index row would
    arrive with `ISIN = NA` and `MwplRow` refuses it.

    **Nothing is computed here.** Utilisation is `futeq_oi / mwpl` and the engine works it out,
    for the three reasons recorded against decision 2 in this module. The headroom figure in
    each row is NSE's own, truncated by NSE to whole shares, not a recomputation.

    **Returns a tuple, not a DataFrame.** Every row has passed `MwplRow.__post_init__`, so a
    contradictory record cannot exist in the result. Convert to a DataFrame with
    `as_dataframe()` at the point of analysis, and read that function's warning first.

    Raises:
        ValueError: the file is missing its expected columns, carries more than one trade
            date, repeats a security, or contains a row `MwplRow` refuses.
    """
    path = Path(path)

    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            wanted = _MWPL_CSV_IN_ZIP.format(stem=path.stem.replace("combineoi_", ""))
            members = [n for n in archive.namelist() if n.lower() == wanted.lower()]
            if not members:
                raise ValueError(
                    f"{path}: no member named {wanted!r}. Found {archive.namelist()}. The XML "
                    f"member is malformed and cannot be used as a fallback."
                )
            with archive.open(members[0]) as handle:
                frame = pd.read_csv(handle, skipinitialspace=True, keep_default_na=False,
                                    dtype=str)
    else:
        frame = pd.read_csv(path, skipinitialspace=True, keep_default_na=False, dtype=str)

    # `skipinitialspace` handles the values; the header needs stripping separately, because
    # NSE writes 'Date, ISIN, Scrip Name, ...' with a space after each comma.
    #
    # `dtype=str` is load-bearing too: without it pandas reads FutEq OI as a float64 before
    # this function sees it, and the exact published figure is gone (see MwplRow.futeq_oi).
    #
    # `keep_default_na=False` is load-bearing, not tidiness. pandas' default missing-value
    # list includes the literal string "NA", which is exactly what NSE writes in the ISIN
    # column for an index row. Without this, that "NA" silently became NaN, str() made it
    # "nan", and the index-row guard in MwplRow never fired. A test caught it.
    frame.columns = [str(c).strip() for c in frame.columns]

    missing = [c for c in _MWPL_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(
            f"{path}: missing column(s) {missing}. Got {list(frame.columns)}. A renamed column "
            f"means the format changed - see the 7 Dec 2026 cutover in docs/READING.md."
        )

    def _exact(text: object, where: Path | str, line: int) -> Decimal:
        try:
            return Decimal(str(text).strip())
        except InvalidOperation as exc:
            raise ValueError(
                f"{where} line {line}: FutEq OI is {text!r}, which is not a number"
            ) from exc

    rows: list[MwplRow] = []
    for position, record in enumerate(frame.to_dict("records"), start=2):
        printed = str(record["Limit for Next Day"]).strip()
        barred = printed == _NO_FRESH_POSITIONS

        if barred:
            headroom: int | None = None
        else:
            try:
                headroom = int(printed)
            except ValueError as exc:
                raise ValueError(
                    f"{path} line {position}: 'Limit for Next Day' is {printed!r}, which is "
                    f"neither a whole number of shares nor {_NO_FRESH_POSITIONS!r}"
                ) from exc

        rows.append(
            MwplRow(
                trade_date=_parse_mwpl_date(record["Date"], path, position),
                isin=str(record["ISIN"]).strip(),
                scrip_name=str(record["Scrip Name"]).strip(),
                symbol=str(record["NSE Symbol"]).strip(),
                mwpl=int(record["MWPL"]),
                notional_oi=int(record["Open Interest"]),
                futeq_oi=_exact(record["Future Equivalent Open Interest"], path, position),
                no_fresh_positions=barred,
                headroom_shares=headroom,
            )
        )

    if not rows:
        raise ValueError(f"{path}: no data rows. A trading day has securities in this file.")

    dates = {r.trade_date for r in rows}
    if len(dates) != 1:
        raise ValueError(
            f"{path}: rows carry {len(dates)} different trade dates ({sorted(dates)}). This "
            f"file describes one day."
        )

    isins = [r.isin for r in rows]
    if len(isins) != len(set(isins)):
        duplicated = sorted({i for i in isins if isins.count(i) > 1})
        raise ValueError(f"{path}: the same ISIN appears more than once: {duplicated}")

    return tuple(rows)


def _parse_mwpl_date(value: object, path: Path, line: int) -> dt.date:
    """`combineoi` writes 30-OCT-2026; `combineoi_deleq` writes 30-10-2026, same exchange and
    same day. Both are accepted so the two files can be compared without the caller caring.
    """
    text = str(value).strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{path} line {line}: cannot read {text!r} as a date")


def as_dataframe(rows: Sequence[MwplRow]) -> "pd.DataFrame":
    """A read-only DataFrame view of parsed rows, for analysis only.

    **Read this before using the result.** The conversion silently weakens the guarantee that
    `MwplRow` exists to provide. `headroom_shares` is `int | None`; pandas has no integer
    column that holds `None`, so the column becomes `float64` and every `None` becomes `NaN`.
    And pandas skips `NaN` by default:

        len(df)                     218
        df.headroom_shares.sum()    the total over 216 rows, no warning
        df.headroom_shares.count()  216, not 218
        df.headroom_shares.mean()   the mean over 216, presented as the mean

    In pure Python the same sum raises `TypeError: unsupported operand type(s) for +: 'int'
    and 'NoneType'`, which is the whole reason `None` was chosen over a number for barred
    scrips - a positive headroom reads as permission, and a stock in ban can sit millions of
    shares under the 95% line while barred. That protection does not survive this function.

    So: treat the result as a read-only view. Never feed it back into the engine. If data has
    to re-enter, it goes through `MwplRow` again, where the invariants are enforced. When
    aggregating `headroom_shares`, say in the output how many rows the figure covers.
    """
    return pd.DataFrame([asdict(row) for row in rows])



# ================================================================ the delta harness's inputs
#
# DECISIONS.md #024. Three readers for the harness that scores nse_delta() and desk_delta():
# FOVOLT (spot in column A, vols in F and N), the F&O bhavcopy (prices, volume, the underlying
# type) and the CM bhavcopy (the cash close, a spot candidate for stocks).
#
# Two kinds of trouble, kept apart:
#   * the FILE cannot be trusted - a missing or renamed column, a second trade date, a date
#     that is not the filename's, a repeated contract, an instrument type no one has seen. That
#     raises ValueError and nothing is read, because a half-read file scores the wrong contracts.
#   * one CELL is unusable - blank, not a number, NaN, infinite, or a price at or below zero.
#     That value becomes NotComputable and the rest of the row still reads, so a blank F does
#     not cost an index the N it needs. The harness checks every value before any delta call,
#     so a NaN never reaches the maths: that is how a NaN price became a fake vol of 1e-06 on
#     13 Nov.
# A NotComputable's `reason` names the file and column only, so the scorer can count by it; the
# line and the raw text go in `detail`.

_FOVOLT_NAME = re.compile(r"^FOVOLT_(\d{2})(\d{2})(\d{4})\.csv$", re.IGNORECASE)
_BHAV_NAME = re.compile(
    r"^BhavCopy_NSE_(FO|CM)_0_0_0_(\d{4})(\d{2})(\d{2})_F_0000\.csv(\.zip)?$", re.IGNORECASE)

#: FOVOLT's headers are formulas ("Underlying Annualised Volatility (F) = E*sqrt(365)"), so a
#: column is found by the letter in its first bracket. All fourteen letters must be there in
#: order, or the format has changed and nothing is read.
_FOVOLT_LABEL = re.compile(r"\(([A-Z])\)")
_FOVOLT_LETTERS = list("ABCDEFGHIJKLMN")

#: The three columns the harness uses, with the start of NSE's name for each. Checked as well as
#: the letter, so a file that kept its letters but moved its meanings is refused.
_FOVOLT_USED = {
    "A": "Underlying Close Price",
    "F": "Underlying Annualised Volatility",
    "N": "Applicable Annualised Volatility",
}

#: FinInstrmTp: the underlying, and whether the contract is an option.
_FO_TYPES = {
    "STO": (Underlying.STOCK, True), "STF": (Underlying.STOCK, False),
    "IDO": (Underlying.INDEX, True), "IDF": (Underlying.INDEX, False),
}

_FO_COLUMNS = {"TradDt", "Sgmt", "Src", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp",
               "ClsPric", "UndrlygPric", "SttlmPric", "TtlTradgVol", "OpnIntrst"}
_CM_COLUMNS = {"TradDt", "Sgmt", "Src", "ISIN", "TckrSymb", "SctySrs", "ClsPric"}


@dataclass(frozen=True)
class FovoltRow:
    """One symbol's line of NSE's FOVOLT file, for the three columns the harness uses.

    close           A, the underlying's close on the file's date: nse_delta()'s spot, read from
                    the file for day D (#024 item 9).
    underlying_vol  F, the underlying's annualised vol: the stock rule, read from D-1's file.
    applicable_vol  N = max(F, L): the index rule, also scored for stocks (#024 item 2).
    """

    trade_date: dt.date
    symbol: str
    close: float | NotComputable
    underlying_vol: float | NotComputable
    applicable_vol: float | NotComputable


@dataclass(frozen=True)
class FoBhavRow:
    """One contract in NSE's F&O bhavcopy.

    `key` has the same shape as a `DeltaFactors` key - symbol, Instrument, expiry, Decimal
    strike, 0 for a future - so the join to Contract_Delta is a lookup. The strike is a Decimal,
    so 100 and 100.00 are one key whichever way each file writes it.
    """

    trade_date: dt.date
    symbol: str
    instrument: Instrument
    expiry: dt.date
    strike: Decimal
    underlying: Underlying
    close: float | NotComputable
    settlement: float | NotComputable
    underlying_price: float | NotComputable
    volume: int | NotComputable
    open_interest: int | NotComputable   # shares, not lots (#026)

    @property
    def key(self) -> tuple:
        return (self.symbol, self.instrument, self.expiry, self.strike)


@dataclass(frozen=True)
class CmRow:
    """One stock's EQ-series close in NSE's CM bhavcopy: the third spot candidate (#024 item 9)."""

    trade_date: dt.date
    symbol: str
    close: float | NotComputable
    isin: str          # so a penalty's close joins row 7 on ISIN, never on a symbol (#033)


# ---------------------------------------------------------------- cells

def _price_cell(text: str | None, *, label: str, where: str) -> float | NotComputable:
    """A price or a vol: a finite number above zero, or NotComputable saying which it is not.

    float() alone is not enough. It accepts "nan" and "inf", and "1_000" as 1000.0, and all
    three would reach the delta maths as numbers.
    """
    raw = "" if text is None else text
    value = raw.strip()
    detail = f"{where}: {raw!r}"
    if not value:
        return NotComputable(f"{label}: blank", detail=detail)
    try:
        if "_" in value:
            raise ValueError(value)
        number = float(value)
    except ValueError:
        return NotComputable(f"{label}: not a number", detail=detail)
    if not math.isfinite(number):
        return NotComputable(f"{label}: not a finite number", detail=detail)
    if number <= 0:
        return NotComputable(f"{label}: not above zero", detail=detail)
    return number


def _volume_cell(text: str | None, *, label: str, where: str) -> int | NotComputable:
    """A count: a traded volume or an open interest in shares, a whole number, zero or more.
    Zero is kept; the caller decides what a zero means."""
    raw = "" if text is None else text
    value = raw.strip()
    detail = f"{where}: {raw!r}"
    if not value:
        return NotComputable(f"{label}: blank", detail=detail)
    try:
        if "_" in value:
            raise InvalidOperation(value)
        number = Decimal(value)
    except InvalidOperation:
        return NotComputable(f"{label}: not a number", detail=detail)
    if not number.is_finite():
        return NotComputable(f"{label}: not a finite number", detail=detail)
    if number != number.to_integral_value():
        return NotComputable(f"{label}: not a whole number", detail=detail)
    if number < 0:
        return NotComputable(f"{label}: below zero", detail=detail)
    return int(number)


def _iso_date(text: str, *, column: str, where: str) -> dt.date:
    try:
        return dt.datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{where}: cannot read {column} {text!r} as a YYYY-MM-DD date") from None


def _one_trade_date(dates: set[dt.date], file_date: dt.date, path: Path) -> dt.date:
    """Every row on one date, and that date the filename's."""
    if len(dates) > 1:
        raise ValueError(
            f"{path}: more than one trade date ({', '.join(str(d) for d in sorted(dates))})")
    (day,) = dates
    if day != file_date:
        raise ValueError(f"{path}: the filename says {file_date} but the rows say {day}")
    return day


# ---------------------------------------------------------------- FOVOLT

def parse_fovolt(path: str | Path) -> dict[str, FovoltRow]:
    """Read NSE's `FOVOLT_<ddmmyyyy>.csv` into one `FovoltRow` per symbol.

    Raises ValueError for a file that cannot be trusted: a name without NSE's date, a missing,
    renamed or reordered column, a row of the wrong length, an unreadable date, a blank or
    repeated symbol, more than one date or a date that is not the filename's, or no rows.
    """
    path = Path(path)
    match = _FOVOLT_NAME.match(path.name)
    if not match:
        raise ValueError(f"{path}: the filename is not NSE's FOVOLT_ddmmyyyy.csv, so it gives "
                         f"no date to check the rows against")
    dd, mm, yyyy = (int(g) for g in match.groups())
    file_date = dt.date(yyyy, mm, dd)

    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    if not rows:
        raise ValueError(f"{path}: empty file, not even a header")
    header = [name.strip() for name in rows[0]]
    columns = _fovolt_columns(header, path)

    out: dict[str, FovoltRow] = {}
    dates: set[dt.date] = set()
    for lineno, cells in enumerate(rows[1:], start=2):
        if all(not cell.strip() for cell in cells):
            continue
        where = f"{path.name} line {lineno}"
        if len(cells) != len(header):
            raise ValueError(f"{where}: {len(cells)} cells, expected {len(header)}")
        try:
            day = dt.datetime.strptime(cells[0].strip(), "%d-%b-%y").date()
        except ValueError:
            raise ValueError(f"{where}: cannot read {cells[0]!r} as a date like 03-Nov-26") from None
        symbol = cells[1].strip().upper()
        if not symbol:
            raise ValueError(f"{where}: no symbol")
        if symbol in out:
            raise ValueError(f"{where}: {symbol} listed twice")
        dates.add(day)
        values = {letter: _price_cell(cells[columns[letter]], label=f"FOVOLT column {letter}",
                                      where=where)
                  for letter in _FOVOLT_USED}
        out[symbol] = FovoltRow(day, symbol, values["A"], values["F"], values["N"])

    if not out:
        raise ValueError(f"{path}: no rows")
    _one_trade_date(dates, file_date, path)
    return out


def _fovolt_columns(header: list[str], path: Path) -> dict[str, int]:
    """The position of each column the harness uses, after checking the whole header."""
    if header[:2] != ["Date", "Symbol"]:
        raise ValueError(f"{path}: the header starts {header[:2]}, expected ['Date', 'Symbol']")
    letters = []
    for name in header[2:]:
        found = _FOVOLT_LABEL.search(name)
        letters.append(found.group(1) if found else None)
    missing = [f"({x})" for x in _FOVOLT_LETTERS if x not in letters]
    if missing:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    if letters != _FOVOLT_LETTERS:
        raise ValueError(f"{path}: the column letters are {letters}, expected A to N in order")
    columns = {letter: 2 + _FOVOLT_LETTERS.index(letter) for letter in _FOVOLT_USED}
    for letter, start in _FOVOLT_USED.items():
        name = header[columns[letter]]
        if not name.startswith(start):
            raise ValueError(f"{path}: column ({letter}) is {name!r}, expected a name starting "
                             f"{start!r}")
    return columns


# ---------------------------------------------------------------- the bhavcopies

def _bhav_records(path: Path, segment: str, required: set[str]):
    """The file's date from its name, and its non-blank rows as (line, dict) pairs.

    Accepts NSE's `.csv.zip` or the `.csv` inside it. A zip must hold exactly one CSV: with two,
    choosing one would be a guess.
    """
    match = _BHAV_NAME.match(path.name)
    if not match or match.group(1).upper() != segment:
        raise ValueError(f"{path}: the filename is not NSE's "
                         f"BhavCopy_NSE_{segment}_0_0_0_YYYYMMDD_F_0000.csv(.zip)")
    file_date = dt.date(int(match.group(2)), int(match.group(3)), int(match.group(4)))

    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise ValueError(f"{path}: expected exactly one CSV inside, found {members}")
            text = archive.read(members[0]).decode("utf-8-sig")
    else:
        text = path.read_text(encoding="utf-8-sig")

    reader = csv.reader(io.StringIO(text))
    header = [name.strip() for name in next(reader, [])]
    missing = required - set(header)
    if missing:
        raise ValueError(f"{path}: missing column(s) {sorted(missing)}")
    records = []
    for lineno, cells in enumerate(reader, start=2):
        if all(not cell.strip() for cell in cells):
            continue
        if len(cells) != len(header):
            raise ValueError(f"{path.name} line {lineno}: {len(cells)} cells, expected {len(header)}")
        records.append((lineno, dict(zip(header, cells))))
    return file_date, records


def parse_fo_bhavcopy(path: str | Path) -> dict[tuple, FoBhavRow]:
    """Read NSE's F&O bhavcopy, `BhavCopy_NSE_FO_0_0_0_<yyyymmdd>_F_0000.csv.zip`, into one
    `FoBhavRow` per contract, keyed as `DeltaFactors` is.

    Raises ValueError for a file that cannot be trusted: a wrong name, a zip without exactly one
    CSV, a missing column, a row not from NSE's FO segment, an unknown FinInstrmTp, an option
    with no CE/PE or no strike, a future with either, an unreadable date, a blank symbol, a
    repeated contract, more than one trade date or a date that is not the filename's, or no rows.
    """
    path = Path(path)
    file_date, records = _bhav_records(path, "FO", _FO_COLUMNS)
    out: dict[tuple, FoBhavRow] = {}
    dates: set[dt.date] = set()
    for lineno, rec in records:
        where = f"{path.name} line {lineno}"
        if (rec["Sgmt"].strip(), rec["Src"].strip()) != ("FO", "NSE"):
            raise ValueError(f"{where}: Sgmt {rec['Sgmt']!r}, Src {rec['Src']!r}; expected FO "
                             f"from NSE")
        kind = rec["FinInstrmTp"].strip()
        if kind not in _FO_TYPES:
            raise ValueError(f"{where}: unknown instrument type {kind!r}; expected one of "
                             f"{sorted(_FO_TYPES)}")
        underlying, is_option = _FO_TYPES[kind]
        symbol = rec["TckrSymb"].strip().upper()
        if not symbol:
            raise ValueError(f"{where}: no symbol")
        dates.add(_iso_date(rec["TradDt"], column="TradDt", where=where))
        expiry = _iso_date(rec["XpryDt"], column="XpryDt", where=where)
        instrument, strike = _fo_instrument_and_strike(rec, is_option, where)

        row = FoBhavRow(
            trade_date=file_date, symbol=symbol, instrument=instrument, expiry=expiry,
            strike=strike, underlying=underlying,
            close=_price_cell(rec["ClsPric"], label="FO bhavcopy ClsPric", where=where),
            settlement=_price_cell(rec["SttlmPric"], label="FO bhavcopy SttlmPric", where=where),
            underlying_price=_price_cell(rec["UndrlygPric"], label="FO bhavcopy UndrlygPric",
                                         where=where),
            volume=_volume_cell(rec["TtlTradgVol"], label="FO bhavcopy TtlTradgVol", where=where),
            open_interest=_volume_cell(rec["OpnIntrst"], label="FO bhavcopy OpnIntrst",
                                       where=where),
        )
        if row.key in out:
            raise ValueError(f"{where}: {symbol} {instrument.value} expiring {expiry} strike "
                             f"{strike} listed twice")
        out[row.key] = row

    if not out:
        raise ValueError(f"{path}: no rows")
    _one_trade_date(dates, file_date, path)
    return out


def _fo_instrument_and_strike(rec: dict, is_option: bool, where: str) -> tuple[Instrument, Decimal]:
    """CE or PE with a strike above zero, or a future with no option type and a strike of 0.

    NSE's F&O bhavcopy writes a future's strike blank; Contract_Delta writes 0. Both become
    Decimal(0) here, as `DeltaFactors` keys a future.
    """
    option_type = rec["OptnTp"].strip()
    text = rec["StrkPric"].strip()
    try:
        strike = Decimal(text) if text else None
    except InvalidOperation:
        raise ValueError(f"{where}: strike {rec['StrkPric']!r} is not a number") from None
    if strike is not None and not strike.is_finite():
        raise ValueError(f"{where}: strike {rec['StrkPric']!r} is not a finite number")

    if is_option:
        if option_type not in ("CE", "PE"):
            raise ValueError(f"{where}: option type {rec['OptnTp']!r} on an option; expected "
                             f"CE or PE")
        if strike is None:
            raise ValueError(f"{where}: an option with no strike")
        if strike <= 0:
            raise ValueError(f"{where}: an option with a strike of {strike}")
        return Instrument(option_type), strike

    if option_type:
        raise ValueError(f"{where}: option type {rec['OptnTp']!r} on a future")
    if strike is not None and strike != 0:
        raise ValueError(f"{where}: a future with a strike of {strike}")
    return Instrument.FUT, Decimal(0)


def parse_cm_bhavcopy(path: str | Path) -> dict[str, CmRow]:
    """Read NSE's CM bhavcopy, `BhavCopy_NSE_CM_0_0_0_<yyyymmdd>_F_0000.csv.zip`, into one
    EQ-series close per symbol.

    Only the EQ series: a stock can also have a block-deal (BL) or other series row on the same
    day, at a different price (SWIGGY on 30 Oct 2026). Every row's date and segment are checked,
    EQ or not.

    Raises ValueError for a wrong name, a zip without exactly one CSV, a missing column, a row
    not from NSE's CM segment, an unreadable date, a blank symbol or ISIN on an EQ row, a second
    EQ row for one symbol, one ISIN on two EQ symbols, more than one trade date or a date that
    is not the filename's, or no EQ rows.
    """
    path = Path(path)
    file_date, records = _bhav_records(path, "CM", _CM_COLUMNS)
    if not records:
        raise ValueError(f"{path}: no rows")
    out: dict[str, CmRow] = {}
    symbol_of_isin: dict[str, str] = {}
    dates: set[dt.date] = set()
    for lineno, rec in records:
        where = f"{path.name} line {lineno}"
        if (rec["Sgmt"].strip(), rec["Src"].strip()) != ("CM", "NSE"):
            raise ValueError(f"{where}: Sgmt {rec['Sgmt']!r}, Src {rec['Src']!r}; expected CM "
                             f"from NSE")
        dates.add(_iso_date(rec["TradDt"], column="TradDt", where=where))
        if rec["SctySrs"].strip() != "EQ":
            continue
        symbol = rec["TckrSymb"].strip().upper()
        if not symbol:
            raise ValueError(f"{where}: no symbol")
        if symbol in out:
            raise ValueError(f"{where}: {symbol} has an EQ row twice")
        isin = rec["ISIN"].strip().upper()
        if not isin:
            raise ValueError(f"{where}: {symbol} has no ISIN")
        if isin in symbol_of_isin:
            raise ValueError(f"{where}: ISIN {isin} is on two EQ symbols, "
                             f"{symbol_of_isin[isin]} and {symbol}")
        symbol_of_isin[isin] = symbol
        out[symbol] = CmRow(file_date, symbol,
                            _price_cell(rec["ClsPric"], label="CM bhavcopy ClsPric", where=where),
                            isin)

    _one_trade_date(dates, file_date, path)
    if not out:
        raise ValueError(f"{path}: no EQ rows")
    return out


def closes_by_isin(rows: Mapping[str, CmRow]) -> dict[str, Decimal | NotComputable]:
    """Each EQ close keyed by ISIN, as a Decimal equal to the number written in the file.

    The reader holds a float. `repr()` of a float is the shortest text that reads back as the
    same float, so for a price written with at most 15 significant digits it is that price's own
    digits ("530.20" reads as 530.2), and Decimal(repr(x)) carries no binary noise. The penalty
    is exact decimals (#033 item 3). A NotComputable close is kept, with its reason.
    """
    out: dict[str, Decimal | NotComputable] = {}
    for row in rows.values():
        out[row.isin] = row.close if isinstance(row.close, NotComputable) else Decimal(repr(row.close))
    return out
