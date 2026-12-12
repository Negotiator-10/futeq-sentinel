"""The data-quality monitor conditions (DECISIONS.md #029 items 2 to 8). Chintamani's.

Each function is one #029 item and returns a list of `Finding`s; an empty list means the
monitor looked and found nothing. The thresholds come only from `MonitorConfig`
(`config/monitors.yaml`), never literals. The types, the loader, the inputs and the tests are
Claude's (`monitor_types.py`, `monitor_config.py`, `tests/test_monitors.py`).

Shared conventions the tests hold every function to:
* Items 2, 5 and 6 compare a stock only when its ISIN is in both sessions; one that appears or
  vanishes is item 7's business. Item 8 checks every stock in today's file (#029, reading 7).
* "Points" are utilisation points: the change in FutEq OI against TODAY's MWPL, x 100, in
  Decimal (`jump_points`).
* The order of the returned findings does not matter.
"""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from sentinel.monitor_config import MonitorConfig
from sentinel.monitor_types import Finding, Level, Monitor, MonitorInputs, Session
from sentinel.parsers import MwplRow

__all__ = [
    "jump_points", "is_split", "futeq_jump", "spike_revert", "row_count", "reset_mwpl",
    "mwpl_other_day", "fo_list", "impossible_values",
]


def jump_points(prev: MwplRow, today: MwplRow) -> Decimal:
    """#029 item 2's measure: (today's FutEq OI - yesterday's) / today's MWPL x 100.

    Signed (a fall is negative) and exact: Decimal throughout, no float.
    """
    change = Decimal(today.futeq_oi) - Decimal(prev.futeq_oi)
    return change / Decimal(today.mwpl) * 100


def is_split(prev: MwplRow, today: MwplRow, cfg: MonitorConfig) -> bool:
    """#029 item 2's split rule: an MWPL ratio of at least `split.min_mwpl_ratio` (x1.9) with
    the open-interest ratio within `split.oi_ratio_tolerance` (25%) of it.

    The ratios are today / yesterday. "Within 25% of it" is |OI ratio / MWPL ratio - 1| <= 0.25.
    A stock with no open interest yesterday has no OI ratio, so it is not a split.
    """
    if prev.notional_oi == 0 or prev.mwpl == 0:
        return False
    # Fractions keep both ratios exact, so x1.9 and the 25% edge are decided exactly.
    mwpl_ratio = Fraction(today.mwpl, prev.mwpl)
    if not cfg.compare("split.min_mwpl_ratio", mwpl_ratio):
        return False
    oi_ratio = Fraction(today.notional_oi, prev.notional_oi)
    return cfg.compare("split.oi_ratio_tolerance", abs(oi_ratio / mwpl_ratio - 1))


def _common(prev: Session, today: Session):
    """(isin, yesterday's row, today's row) for every stock in both sessions."""
    for isin, t in today.rows.items():
        p = prev.rows.get(isin)
        if p is not None:
            yield isin, p, t


def futeq_jump(prev: Session, today: Session, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 2: an ALERT for each stock whose |points| is above the threshold.

    `futeq_jump.expiry_pts` (21) when either session is an expiry day (into or out of expiry),
    `futeq_jump.normal_pts` (12) otherwise. A stock whose MWPL changed is checked the same way,
    unless `is_split`. Each finding carries the signed points. Takes two sessions rather than
    `MonitorInputs` so that item 3 can ask it about yesterday's pair.
    """
    expiry_pair = prev.is_expiry or today.is_expiry
    threshold = "futeq_jump.expiry_pts" if expiry_pair else "futeq_jump.normal_pts"
    found = []
    for isin, p, t in _common(prev, today):
        if is_split(p, t, cfg):
            continue      # the share count changed, not the position
        pts = jump_points(p, t)
        if cfg.compare(threshold, abs(pts)):
            kind = "into or out of expiry" if expiry_pair else "on a normal pair"
            found.append(Finding(
                Monitor.FUTEQ_JUMP, Level.ALERT, isin, t.symbol,
                f"FutEq OI moved {pts} utilisation points from {prev.date} to {today.date} "
                f"({kind}), above {cfg.value(threshold)}", points=pts))
    return found


def spike_revert(inputs: MonitorInputs, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 3: a NOTICE when yesterday's pair had an item 2 jump and today's points move
    back the other way by more than `spike_revert.move_back_pts` (4.5).

    Yesterday's jumps are `futeq_jump(sessions[2], sessions[1], cfg)`; with fewer than three
    sessions there is no yesterday's pair, so nothing to find. A stock that splits today is not
    a move back. Each finding carries today's signed points.
    """
    if len(inputs.sessions) < 3:
        return []
    today, yesterday = inputs.today, inputs.yesterday
    found = []
    for jump in futeq_jump(inputs.sessions[2], yesterday, cfg):
        p, t = yesterday.rows.get(jump.isin), today.rows.get(jump.isin)
        if p is None or t is None or is_split(p, t, cfg):
            continue
        pts = jump_points(p, t)
        moved_back = pts * jump.points < 0          # opposite signs
        if moved_back and cfg.compare("spike_revert.move_back_pts", abs(pts)):
            found.append(Finding(
                Monitor.SPIKE_REVERT, Level.NOTICE, jump.isin, t.symbol,
                f"after {jump.points} pts into {yesterday.date}, moved back {pts} pts on "
                f"{today.date}: possible bad print", points=pts))
    return found


def row_count(prev: Session, today: Session, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 4: the drop is yesterday's row count minus today's (net).

    Above `row_count.refuse_drop_rows` (10): one REFUSE for the file. Otherwise above
    `row_count.notice_drop_rows` (4): one NOTICE for the file. Both name no stock (isin None).
    """
    drop = len(prev.rows) - len(today.rows)
    where = f"combineoi for {today.date} has {len(today.rows)} rows, {drop} fewer than {prev.date}"
    if cfg.compare("row_count.refuse_drop_rows", drop):
        return [Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None,
                        f"{where}: above {cfg.value('row_count.refuse_drop_rows')}, so the file "
                        f"is treated as cut short")]
    if cfg.compare("row_count.notice_drop_rows", drop):
        return [Finding(Monitor.ROW_COUNT, Level.NOTICE, None, None,
                        f"{where}: above {cfg.value('row_count.notice_drop_rows')}")]
    return []


def reset_mwpl(prev: Session, today: Session, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 5: on a reset day only, a NOTICE for each stock whose new MWPL is outside
    exactly `band_low` to `band_high` times the old, with `rounding_shares` allowed either side,
    unless `is_split`.

    Outside means new < band_low x old - rounding_shares, or new > band_high x old +
    rounding_shares, in exact arithmetic (the band values are Fractions). Nothing on other days.
    """
    if not today.is_reset:
        return []
    low = Fraction(cfg.value("reset_mwpl.band_low"))
    high = Fraction(cfg.value("reset_mwpl.band_high"))
    slack = Fraction(cfg.value("reset_mwpl.rounding_shares"))
    found = []
    for isin, p, t in _common(prev, today):
        outside = t.mwpl < low * p.mwpl - slack or t.mwpl > high * p.mwpl + slack
        if outside and not is_split(p, t, cfg):
            found.append(Finding(
                Monitor.RESET_MWPL, Level.NOTICE, isin, t.symbol,
                f"reset on {today.date}: MWPL {p.mwpl} -> {t.mwpl}, outside {low} to {high} "
                f"of the old"))
    return found


def mwpl_other_day(prev: Session, today: Session, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 6: on a day that is not a reset day, every stock whose MWPL changed gets a
    finding: NOTICE, or ALERT for all of them when their number reaches
    `mwpl_other_days.alert_stocks` (3). Splits count. Nothing on a reset day (item 5's).
    """
    if today.is_reset:
        return []
    changed = [(isin, p, t) for isin, p, t in _common(prev, today) if t.mwpl != p.mwpl]
    many = cfg.compare("mwpl_other_days.alert_stocks", len(changed))
    level = Level.ALERT if many else Level.NOTICE
    why = (f"{len(changed)} stocks changed MWPL on {today.date}, not a reset day" if many
           else f"MWPL changed on {today.date}, not a reset day: check for a corporate action")
    return [Finding(Monitor.MWPL_OTHER_DAY, level, isin, t.symbol,
                    f"{why} ({p.mwpl} -> {t.mwpl})") for isin, p, t in changed]


def fo_list(inputs: MonitorInputs, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 7: one finding per stock that appears, vanishes or is renamed today.

    Appears (ISIN in today, not yesterday):
    * the same symbol vanished today under another ISIN: an ISIN change, NOTICE (one finding,
      on the new ISIN; the old ISIN's vanishing is not a second finding);
    * the ISIN, or the symbol, is in `seen_isins` / `seen_symbols`: a return, NOTICE;
    * otherwise an addition: NOTICE if yesterday was an expiry day, ALERT if not.
    Vanishes (ISIN in yesterday, not today, and not an ISIN change):
    * today is an expiry day: NOTICE, or ALERT for every one of them when their number is above
      `fo_list.expiry_vanish_alert_stocks` (4);
    * open interest zero in each of the last `fo_list.zero_sessions_before_exit` (2) sessions
      before today: NOTICE (fewer sessions on hand than that is not enough);
    * otherwise ALERT: a dropped row or an unannounced exit, which a person must look at.
    Renamed (same ISIN, a different symbol from yesterday): NOTICE.
    """
    today, yesterday = inputs.today, inputs.yesterday
    day = today.date
    appeared = [i for i in today.rows if i not in yesterday.rows]
    vanished = [i for i in yesterday.rows if i not in today.rows]
    vanished_by_symbol = {yesterday.rows[i].symbol: i for i in vanished}
    found = []

    # Appears.
    isin_changed = set()      # old ISINs replaced today: not vanishings
    for isin in appeared:
        t = today.rows[isin]
        old = vanished_by_symbol.get(t.symbol)
        if old is not None:
            isin_changed.add(old)
            level, why = Level.NOTICE, f"ISIN change for {t.symbol} on {day}: {old} -> {isin}"
        elif isin in inputs.seen_isins or t.symbol in inputs.seen_symbols:
            level, why = Level.NOTICE, f"{t.symbol} returned to the list on {day}"
        elif yesterday.is_expiry:
            level, why = Level.NOTICE, f"{t.symbol} added on {day}, the session after an expiry"
        else:
            level, why = Level.ALERT, (f"{t.symbol} added on {day}, which is not the session "
                                       f"after an expiry")
        found.append(Finding(Monitor.FO_LIST, level, isin, t.symbol, why))

    # Vanishes.
    gone = [i for i in vanished if i not in isin_changed]
    if today.is_expiry:
        too_many = cfg.compare("fo_list.expiry_vanish_alert_stocks", len(gone))
        level = Level.ALERT if too_many else Level.NOTICE
        for isin in gone:
            sym = yesterday.rows[isin].symbol
            why = (f"{sym} is one of {len(gone)} stocks gone on expiry day {day}: more than "
                   f"{cfg.value('fo_list.expiry_vanish_alert_stocks')}, so the file may be cut "
                   f"short" if too_many else f"{sym} left the list on expiry day {day}")
            found.append(Finding(Monitor.FO_LIST, level, isin, sym, why))
    else:
        for isin in gone:
            sym = yesterday.rows[isin].symbol
            zeros = 0                  # consecutive sessions at zero OI, counting back
            for s in inputs.sessions[1:]:
                r = s.rows.get(isin)
                if r is None or r.notional_oi != 0:
                    break
                zeros += 1
            if cfg.compare("fo_list.zero_sessions_before_exit", zeros):
                found.append(Finding(Monitor.FO_LIST, Level.NOTICE, isin, sym,
                                     f"{sym} left the list on {day} after {zeros} sessions at "
                                     f"zero open interest"))
            else:
                found.append(Finding(Monitor.FO_LIST, Level.ALERT, isin, sym,
                                     f"{sym} vanished on {day}, not an expiry day, after only "
                                     f"{zeros} session(s) at zero open interest: a dropped row "
                                     f"or an unannounced exit"))

    # Renamed.
    for isin, p, t in _common(yesterday, today):
        if t.symbol != p.symbol:
            found.append(Finding(Monitor.FO_LIST, Level.NOTICE, isin, t.symbol,
                                 f"renamed on {day}: {p.symbol} -> {t.symbol}"))
    return found


def impossible_values(prev: Session, today: Session, cfg: MonitorConfig) -> list[Finding]:
    """#029 item 8, on today's rows:
    * FutEq OI above Open Interest: ALERT (never seen; impossible under the one-side reading).
    * Open Interest or FutEq OI zero: NOTICE if the stock is exiting, ALERT if not. Exiting is
      zero on an expiry day, or still zero the session after one (zero in `prev`, an expiry).
    Every stock in today's file is checked, including one that is new today: the checks need
    only today's row. Yesterday's row is read only for "still zero after an expiry"; a stock
    with no row yesterday can't be still zero, so its zero alerts.
    """
    def has_zero(r: MwplRow) -> bool:
        return r.notional_oi == 0 or r.futeq_oi == 0

    found = []
    for isin, t in today.rows.items():
        p = prev.rows.get(isin)          # None for a stock new today
        if t.futeq_oi > t.notional_oi:
            found.append(Finding(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, isin, t.symbol,
                                 f"FutEq OI {t.futeq_oi} is above Open Interest "
                                 f"{t.notional_oi} on {today.date}"))
        if has_zero(t):
            still_zero = prev.is_expiry and p is not None and has_zero(p)
            exiting = today.is_expiry or still_zero
            level = Level.NOTICE if exiting else Level.ALERT
            why = "exiting F&O" if exiting else "not an exiting stock"
            found.append(Finding(Monitor.IMPOSSIBLE_VALUE, level, isin, t.symbol,
                                 f"a zero on {today.date} (Open Interest {t.notional_oi}, "
                                 f"FutEq OI {t.futeq_oi}): {why}"))
    return found
