"""Measurements for the data-quality monitors (DECISIONS #021 item 6), before any threshold.

Reads every `combineoi_<ddmmyyyy>.zip` in `data/`, the verified calendar, and the F&O bhavcopies
on disk, and prints observations only: no threshold is chosen here.

    python scripts/dq_measure.py > data/runs/dq_measure_17nov.txt

Every figure names the files it came from. Day-pairs are consecutive sessions on disk, split
into four kinds before any distribution is taken:

* gap         - a session the calendar expects is missing between the two files;
* mwpl        - the stock's MWPL changed between the two files (a reset or a single-stock move);
* expiry      - the LATER file is a monthly expiry day E. combineoi_E already excludes the
                contracts expiring on E (checked on 27 Oct 2026 against that day's F&O
                bhavcopy: 191 of 213 stocks equal the bhavcopy without the 27 Oct contracts,
                0 with them), so the fall shows on the pair (session before E, E);
* post_expiry - the earlier file is E: the pair (E, next session), when new contracts open;
* new_stock   - a stock new to the file in this window, before its first expiry here;
* normal      - none of these.

Expiry dates are not in any file on disk for most of the window. They are DERIVED here as the
last Tuesday of the month, moved earlier to the previous session when that Tuesday has none
(READING.md, "NSE's expiry calendar"), and each derived date is then checked against the
market-wide Open Interest. #014 item 4 (read the expiry field, never compute it) governs the
engine; this is a measurement, and the check against the data is what stands in for the field.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import math
import re
import sys
import zipfile
from collections import Counter, defaultdict
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sentinel.calendar import DayKind, load_calendar  # noqa: E402
from sentinel.parsers import parse_mwpl_file  # noqa: E402

DATA = ROOT / "data"
NAME = re.compile(r"combineoi_(\d{2})(\d{2})(\d{4})\.zip$")


def fname(day: dt.date) -> str:
    return f"combineoi_{day:%d%m%Y}.zip"


def pct(sorted_vals: list[float], q: float) -> float:
    """Nearest-rank percentile on an already sorted list."""
    if not sorted_vals:
        return float("nan")
    k = max(0, min(len(sorted_vals) - 1, math.ceil(q / 100 * len(sorted_vals)) - 1))
    return sorted_vals[k]


def spread(label: str, vals: list[float], fmt: str = "{:.4f}") -> str:
    v = sorted(vals)
    if not v:
        return f"  {label}: none"
    cells = [f"n={len(v)}"] + [
        f"p{q}=" + fmt.format(pct(v, q)) for q in (50, 90, 99, 99.9)
    ] + ["max=" + fmt.format(v[-1])]
    return f"  {label}: " + ", ".join(cells)


def load_all():
    days: dict[dt.date, dict[str, object]] = {}
    problems: list[str] = []
    for p in sorted(DATA.glob("combineoi_*.zip")):
        m = NAME.search(p.name)
        if not m:
            continue
        day = dt.date(int(m[3]), int(m[2]), int(m[1]))
        try:
            rows = parse_mwpl_file(p)
        except ValueError as exc:
            problems.append(f"{p.name}: parser refused: {exc}")
            continue
        inside = {r.trade_date for r in rows}
        if inside != {day}:
            problems.append(f"{p.name}: dated {sorted(inside)} inside, {day} in its name")
        days[day] = {r.isin: r for r in rows}
    return days, problems


def expected_sessions(cal, start: dt.date, end: dt.date):
    out, unknown = [], []
    d = start
    while d <= end:
        k = cal.kind(d)
        if k is DayKind.UNKNOWN:
            unknown.append(d)
        elif k.has_session:
            out.append(d)
        d += dt.timedelta(days=1)
    return out, unknown


def derived_expiries(cal, start: dt.date, end: dt.date):
    """Last Tuesday of each month, moved earlier while the calendar has no session that day."""
    out = []
    y, mth = start.year, start.month
    while (y, mth) <= (end.year, end.month):
        nxt = dt.date(y + (mth == 12), mth % 12 + 1, 1)
        d = nxt - dt.timedelta(days=1)
        while d.weekday() != 1:  # Tuesday
            d -= dt.timedelta(days=1)
        note = "Tuesday"
        while cal.kind(d) is not DayKind.TRADING:
            if cal.kind(d) is DayKind.UNKNOWN:
                note = "calendar does not cover it"
                break
            d -= dt.timedelta(days=1)
            note = f"moved earlier to {d:%a}"
        out.append((d, note))
        y, mth = (y + 1, 1) if mth == 12 else (y, mth + 1)
    return out


def main() -> int:
    cal = load_calendar()
    days, problems = load_all()
    dates = sorted(days)
    first, last = dates[0], dates[-1]
    print("# Data-quality measurements, observations only (DECISIONS #021 item 6)")
    print(f"combineoi files read: {len(dates)}, {first} ({fname(first)}) to {last} ({fname(last)})")
    print(f"calendar: {cal!r}")
    print()

    # ------------------------------------------------------------ 0. files against the calendar
    print("## 0. Files against the calendar")
    exp, unknown = expected_sessions(cal, first, last)
    missing = [d for d in exp if d not in days]
    extra = [d for d in dates if cal.kind(d) not in (DayKind.TRADING, DayKind.SPECIAL_SESSION)]
    print(f"sessions the calendar expects, {first} to {last}: {len(exp)}")
    print(f"dates the calendar does not cover: {len(unknown)}" + (f" {unknown[:5]}..." if unknown else ""))
    print(f"expected sessions with no combineoi file: {len(missing)} {[str(d) for d in missing]}")
    print(f"combineoi files on a day with no session: {len(extra)} {[str(d) for d in extra]}")
    secban = {dt.datetime.strptime(p.stem.split('_')[-1], '%d%m%Y').date()
              for p in DATA.glob("fo_secban_*.csv")}
    print(f"fo_secban files: {len(secban)}; expected sessions with none: "
          f"{[str(d) for d in exp if d not in secban]}")
    print(f"parser or date problems: {len(problems)}")
    for p in problems:
        print(f"  {p}")
    print()

    # ------------------------------------------------------------ pairs and expiries
    pairs = list(zip(dates, dates[1:]))
    exp_set = set(exp)

    def is_gap(a, b):
        between = [d for d in exp if a < d < b]
        return bool(between), between

    total_oi = {d: sum(r.notional_oi for r in days[d].values()) for d in dates}
    total_fe = {d: float(sum(r.futeq_oi for r in days[d].values())) for d in dates}

    print("## 1. Monthly expiries: derived, then checked against market-wide Open Interest")
    print("P = session before expiry day E, N = session after. Total = sum over every stock.")
    exps = derived_expiries(cal, first, last)
    pair_change = {}
    for a, b in pairs:
        pair_change[(a, b)] = (total_oi[b] / total_oi[a] - 1, total_fe[b] / total_fe[a] - 1)
    expiry_days = set()
    print(f"{'E':<12}{'how':<22}{'OI P->E':>9}{'FutEq P->E':>12}{'OI E->N':>9}{'FutEq E->N':>12}  files P, E, N")
    for e, note in exps:
        if e not in days:
            print(f"{e!s:<12}{note:<22}  no file for E")
            continue
        before = [d for d in dates if d < e]
        later = [d for d in dates if d > e]
        if not before or not later:
            print(f"{e!s:<12}{note:<22}  no file before or after")
            continue
        p, n = before[-1], later[0]
        expiry_days.add(e)
        oi1, fe1 = pair_change[(p, e)]
        oi2, fe2 = pair_change[(e, n)]
        print(f"{e!s:<12}{note:<22}{oi1:>+9.2%}{fe1:>+12.2%}{oi2:>+9.2%}{fe2:>+12.2%}  "
              f"{fname(p)}, {fname(e)}, {fname(n)}")
    # Why the fall lands on E: combineoi_E against E's F&O bhavcopy, where one is on disk.
    for e in sorted(expiry_days):
        bh = DATA / f"BhavCopy_NSE_FO_0_0_0_{e:%Y%m%d}_F_0000.csv.zip"
        if not bh.exists():
            continue
        with_e, without_e = defaultdict(int), defaultdict(int)
        with zipfile.ZipFile(bh) as z, z.open(z.namelist()[0]) as fh:
            for rec in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8")):
                if rec["FinInstrmTp"] not in ("STF", "STO"):
                    continue
                oi = int(float(rec["OpnIntrst"] or 0))
                with_e[rec["TckrSymb"]] += oi
                if rec["XpryDt"] != e.isoformat():
                    without_e[rec["TckrSymb"]] += oi
        rows = days[e].values()
        eq_with = sum(1 for r in rows if r.notional_oi == with_e.get(r.symbol))
        eq_without = sum(1 for r in rows if r.notional_oi == without_e.get(r.symbol))
        print(f"\n{fname(e)} against {bh.name}, {len(rows)} stocks: Open Interest equals the "
              f"bhavcopy WITH the {e} contracts on {eq_with}, WITHOUT them on {eq_without}, "
              f"neither on {len(rows) - eq_with - eq_without}. Totals: combineoi "
              f"{sum(r.notional_oi for r in rows):,}; bhavcopy with {sum(with_e.values()):,}, "
              f"without {sum(without_e.values()):,}.")
    others = sorted((pair_change[ab][0] for ab in pairs if ab[1] not in expiry_days
                     and ab[0] not in expiry_days))
    print(f"\nTotal OI change on every other pair: min {others[0]:+.2%}, p1 {pct(others, 1):+.2%}, "
          f"median {pct(others, 50):+.2%}, p99 {pct(others, 99):+.2%}, max {others[-1]:+.2%} "
          f"(n={len(others)})")
    ranked = sorted(pairs, key=lambda ab: pair_change[ab][0])[:16]
    print("The 16 largest falls in total Open Interest across all pairs:")
    for a, b in ranked:
        oi, fe = pair_change[(a, b)]
        tag = "ends on a derived expiry" if b in expiry_days else "NOT an expiry pair"
        print(f"  {a} -> {b}: OI {oi:+.2%}, FutEq {fe:+.2%}  ({tag})")
    print()

    # ------------------------------------------------------------ per-stock changes
    # New to the file in this window: an ISIN and symbol never seen before, not on day one.
    seen_isin, seen_sym = set(days[first]), {r.symbol for r in days[first].values()}
    first_expiry_after: dict[str, dt.date] = {}
    sorted_exp = sorted(expiry_days)
    for d in dates[1:]:
        for i, r in days[d].items():
            if i not in seen_isin and r.symbol not in seen_sym:
                fx = [e for e in sorted_exp if e >= d]
                first_expiry_after[i] = fx[0] if fx else dt.date.max
        seen_isin |= set(days[d])
        seen_sym |= {r.symbol for r in days[d].values()}

    cats: dict[str, list[dict]] = defaultdict(list)
    gaps = []
    for a, b in pairs:
        gap, between = is_gap(a, b)
        if gap:
            gaps.append((a, b, between))
        for isin, rb in days[b].items():
            ra = days[a].get(isin)
            if ra is None:
                continue
            fa, fb = float(ra.futeq_oi), float(rb.futeq_oi)
            rec = dict(
                a=a, b=b, isin=isin, sym=rb.symbol,
                fa=fa, fb=fb, oa=ra.notional_oi, ob=rb.notional_oi,
                ma=ra.mwpl, mb=rb.mwpl,
                fe_rel=(fb / fa - 1) if fa else math.inf,
                oi_rel=(rb.notional_oi / ra.notional_oi - 1) if ra.notional_oi else math.inf,
                fe_pts=(fb - fa) / rb.mwpl * 100,  # utilisation points, of b's MWPL
            )
            if gap:
                cats["gap"].append(rec)
            elif ra.mwpl != rb.mwpl:
                cats["mwpl"].append(rec)
            elif b in expiry_days:
                cats["expiry"].append(rec)
            elif a in expiry_days:
                cats["post_expiry"].append(rec)
            elif isin in first_expiry_after and b <= first_expiry_after[isin]:
                cats["new_stock"].append(rec)
            else:
                cats["normal"].append(rec)

    print("## 2. Pairs that span a missing session (kept out of the one-day figures)")
    print(f"{len(gaps)} pairs" + ("" if gaps else ": none"))
    for a, b, between in gaps:
        print(f"  {fname(a)} -> {fname(b)}: missing {[str(d) for d in between]}")
    print()

    for sec, cat in zip("abcd", ("normal", "expiry", "post_expiry", "new_stock")):
        recs = cats[cat]
        runoff = [r for r in recs if r["fb"] == 0 and r["fa"] > 0]
        if cat == "expiry":
            recs = [r for r in recs if not (r["fb"] == 0 and r["fa"] > 0)]
        print(f"## 3{sec}. One-day changes per stock, {cat} pairs "
              f"({len({(r['a'], r['b']) for r in recs})} day-pairs, {len(recs)} stock-pairs)")
        if runoff:
            print(f"  run-offs to zero (a stock leaving F&O; kept out of the figures below): {len(runoff)}")
            for r in runoff:
                print(f"    {r['sym']:<12}{r['a']} -> {r['b']}: FutEq {r['fa']:,.0f} -> 0, "
                      f"{r['fe_pts']:+.2f} pts ({fname(r['a'])} -> {fname(r['b'])})")
        fin = [r for r in recs if math.isfinite(r["fe_rel"]) and math.isfinite(r["oi_rel"])]
        print(f"  stock-pairs with a zero on the earlier day (relative change undefined): "
              f"{len(recs) - len(fin)}")
        print(spread("|FutEq OI relative change|", [abs(r["fe_rel"]) for r in fin]))
        print(spread("|Open Interest relative change|", [abs(r["oi_rel"]) for r in fin]))
        print(spread("|FutEq OI change, utilisation points|", [abs(r["fe_pts"]) for r in recs], "{:.3f}"))
        print(spread("FutEq OI rises, utilisation points", [r["fe_pts"] for r in recs if r["fe_pts"] > 0], "{:.3f}"))
        print(spread("FutEq OI falls, utilisation points (abs)", [-r["fe_pts"] for r in recs if r["fe_pts"] < 0], "{:.3f}"))
        per_stock = defaultdict(float)
        per_stock_rel = defaultdict(float)
        for r in fin:
            per_stock[r["sym"]] = max(per_stock[r["sym"]], abs(r["fe_pts"]))
            per_stock_rel[r["sym"]] = max(per_stock_rel[r["sym"]], abs(r["oi_rel"]))
        print(spread("each stock's own largest |FutEq change|, utilisation points", list(per_stock.values()), "{:.3f}"))
        print(spread("each stock's own largest |OI relative change|", list(per_stock_rel.values())))
        if cat == "expiry":
            ups = sum(1 for r in recs if r["fe_pts"] > 0)
            print(f"  stock-pairs where FutEq OI ROSE across an expiry: {ups} of {len(recs)}")
            print(spread("Open Interest relative change across expiry (signed: falls are negative)",
                         [r["oi_rel"] for r in fin]))
        for key, label, f in (
            ("fe_pts", "FutEq OI change, utilisation points", "{:+.3f}"),
            ("fe_rel", "FutEq OI relative change", "{:+.2%}"),
            ("oi_rel", "Open Interest relative change", "{:+.2%}"),
        ):
            print(f"  Largest 12 by |{label}|:")
            for r in sorted(fin, key=lambda r: -abs(r[key]))[:12]:
                print(f"    {r['sym']:<12}{r['a']} -> {r['b']}  {f.format(r[key])}  "
                      f"FutEq {r['fa']:,.0f} -> {r['fb']:,.0f}  OI {r['oa']:,} -> {r['ob']:,}  "
                      f"MWPL {r['mb']:,}  ({fname(r['a'])} -> {fname(r['b'])})")
        print()

    # ------------------------------------------------------------ row counts
    print("## 4. Row count per file, and its one-day changes")
    counts = {d: len(days[d]) for d in dates}
    cvals = sorted(counts.values())
    print(f"rows per file: min {cvals[0]}, median {pct(cvals, 50)}, max {cvals[-1]}")
    by_count = Counter(counts.values())
    print("files per row count: " + ", ".join(f"{k}: {v}" for k, v in sorted(by_count.items())))
    print("every pair where the membership changed; each addition and removal is classified in 5:")
    adds_all, rems_all = [], []
    for a, b in pairs:
        sa, sb = set(days[a]), set(days[b])
        add, rem = sb - sa, sa - sb
        adds_all += [(a, b, i) for i in add]
        rems_all += [(a, b, i) for i in rem]
        if add or rem:
            tag = " [b is an expiry day]" if b in expiry_days else (
                " [a is an expiry day]" if a in expiry_days else "")
            print(f"  {a} -> {b}: {counts[a]} -> {counts[b]} ({counts[b] - counts[a]:+d}); "
                  f"added {len(add)}, removed {len(rem)}{tag}")
    print()

    print("## 5. Stocks added to and removed from combineoi, classified from the files alone")
    print("  ISIN CHANGE: the same symbol leaves under one ISIN and arrives under another in one pair.")
    print("  NEW: an ISIN and symbol not seen earlier in the window. RETURNED: an ISIN seen before.")
    print("  EXIT: never returns. ABSENT: returns later under the same ISIN.")
    later_isins = defaultdict(set)
    for d in dates:
        for i in days[d]:
            later_isins[i].add(d)
    def kind_add(a, b, i):
        sym = days[b][i].symbol
        if any(days[a][j].symbol == sym for j in set(days[a]) - set(days[b])):
            return "ISIN CHANGE"
        if any(d < b for d in later_isins[i]):
            return "RETURNED"
        return "NEW" if i in first_expiry_after else "?"
    def kind_rem(a, b, i):
        sym = days[a][i].symbol
        if any(days[b][j].symbol == sym for j in set(days[b]) - set(days[a])):
            return "ISIN CHANGE"
        return "ABSENT" if any(d > a for d in later_isins[i]) else "EXIT"
    for a, b, i in sorted(adds_all, key=lambda t: (t[1], days[t[1]][t[2]].symbol)):
        r = days[b][i]
        print(f"  ADDED   {b}  {kind_add(a, b, i):<12}{r.symbol:<12}{i}  MWPL {r.mwpl:,}  "
              f"OI {r.notional_oi:,}  FutEq {float(r.futeq_oi):,.0f}  ({fname(b)})")
    for a, b, i in sorted(rems_all, key=lambda t: (t[1], days[t[0]][t[2]].symbol)):
        r = days[a][i]
        back = sorted(d for d in later_isins[i] if d > a)
        extra = f", back {back[0]}" if back else ""
        print(f"  REMOVED {b}  {kind_rem(a, b, i):<12}{r.symbol:<12}{i}  last OI {r.notional_oi:,}  "
              f"last FutEq {float(r.futeq_oi):,.0f}{extra}  "
              f"{'[gone on an expiry day] ' if b in expiry_days else ''}({fname(a)} -> {fname(b)})")
    # symbol and ISIN changes
    sym_by_isin = defaultdict(set)
    isin_by_sym = defaultdict(set)
    for d in dates:
        for i, r in days[d].items():
            sym_by_isin[i].add(r.symbol)
            isin_by_sym[r.symbol].add(i)
    print("  ISINs that appear under more than one symbol: "
          f"{ {i: sorted(s) for i, s in sym_by_isin.items() if len(s) > 1} }")
    print("  symbols that appear under more than one ISIN: "
          f"{ {s: sorted(i) for s, i in isin_by_sym.items() if len(i) > 1} }")
    print()

    # ------------------------------------------------------------ MWPL changes
    print("## 6. MWPL changes")
    by_pair = defaultdict(list)
    for r in cats["mwpl"]:
        by_pair[(r["a"], r["b"])].append(r)
    for r in cats["gap"]:
        if r["ma"] != r["mb"]:
            by_pair[(r["a"], r["b"])].append(r)
    for (a, b), recs in sorted(by_pair.items()):
        n_common = len(set(days[a]) & set(days[b]))
        ratios = sorted(r["mb"] / r["ma"] for r in recs)
        quarter = b.month in (1, 4, 7, 10) and not any(
            d.month == b.month and d < b for d in dates if d.year == b.year)
        tag = "first session of a quarter month" if quarter else "other day"
        print(f"  {a} -> {b} [{tag}]: {len(recs)} of {n_common} stocks changed; new/old MWPL "
              f"min {ratios[0]:.4f}, p10 {pct(ratios, 10):.4f}, median {pct(ratios, 50):.4f}, "
              f"p90 {pct(ratios, 90):.4f}, max {ratios[-1]:.4f}  ({fname(a)} -> {fname(b)})")
        if quarter:
            outside = [r for r in recs if not (2 / 3 - 1e-9 <= r["mb"] / r["ma"] <= 1.5 + 1e-9)]
            for r in outside:
                print(f"      outside x0.6667..x1.5: {r['sym']} MWPL {r['ma']:,} -> {r['mb']:,} "
                      f"(x{r['mb'] / r['ma']:.4f}); OI x{(r['ob'] / r['oa']) if r['oa'] else float('nan'):.4f}")
        if not quarter or len(recs) <= 3:
            for r in recs:
                print(f"      {r['sym']:<12}MWPL {r['ma']:,} -> {r['mb']:,} (x{r['mb'] / r['ma']:.4f}); "
                      f"OI {r['oa']:,} -> {r['ob']:,} (x{(r['ob'] / r['oa']) if r['oa'] else float('nan'):.4f}); "
                      f"FutEq x{(r['fb'] / r['fa']) if r['fa'] else float('nan'):.4f}")
    print()

    # ------------------------------------------------------------ suspected data errors
    print("## 7. Suspected data errors: screens, each a question for a person, not a verdict")
    n = 0
    print("  (a) FutEq OI above Open Interest:")
    for d in dates:
        for r in days[d].values():
            if float(r.futeq_oi) > r.notional_oi:
                n += 1
                if n <= 20:
                    print(f"      {d} {r.symbol}: FutEq {float(r.futeq_oi):,.2f} > OI {r.notional_oi:,} ({fname(d)})")
    print(f"      total: {n}")
    print("  (b) zero Open Interest or zero FutEq OI:")
    z = [(d, r) for d in dates for r in days[d].values() if r.notional_oi == 0 or r.futeq_oi == 0]
    for d, r in z[:20]:
        print(f"      {d} {r.symbol}: OI {r.notional_oi:,}, FutEq {float(r.futeq_oi):,.2f} ({fname(d)})")
    print(f"      total: {len(z)}")
    print("  (c) Limit for Next Day not equal to 0.95 x MWPL - FutEq OI, truncated:")
    bad = []
    for d in dates:
        for r in days[d].values():
            if r.headroom_shares is None:
                continue
            want = int((Decimal("0.95") * r.mwpl - r.futeq_oi).to_integral_value(rounding=ROUND_DOWN))
            if want != r.headroom_shares:
                bad.append((d, r, want))
    for d, r, want in bad[:20]:
        print(f"      {d} {r.symbol}: published {r.headroom_shares:,}, formula {want:,} ({fname(d)})")
    print(f"      total: {len(bad)}")
    print("  (d) spike and revert: a normal-pair move followed by the opposite move the next pair.")
    print("      Ranked by the smaller of the two moves, in utilisation points; top 15 shown.")
    print("      Both legs must be normal pairs, so expiries and corporate actions are excluded.")
    nxt = {}
    for r in cats["normal"]:
        nxt[(r["a"], r["isin"])] = r
    sr = []
    for r in cats["normal"]:
        r2 = nxt.get((r["b"], r["isin"]))
        if r2 and r["fe_pts"] * r2["fe_pts"] < 0:
            sr.append((min(abs(r["fe_pts"]), abs(r2["fe_pts"])), r, r2))
    sr.sort(key=lambda t: -t[0])
    for s, r, r2 in sr[:15]:
        print(f"      {r['sym']:<12}{r['a']} -> {r['b']} -> {r2['b']}: FutEq {r['fa']:,.0f} -> "
              f"{r['fb']:,.0f} -> {r2['fb']:,.0f} ({r['fe_pts']:+.2f}, {r2['fe_pts']:+.2f} pts); "
              f"OI {r['oa']:,} -> {r['ob']:,} -> {r2['ob']:,}")
    print(spread("      smaller-of-two-moves across every reverting pair", [t[0] for t in sr], "{:.3f}"))
    print()

    # ------------------------------------------------------------ lot sizes
    print("## 8. Lot sizes, from the F&O bhavcopies on disk (observations only; monitor parked)")
    lots = {}
    for p in sorted(DATA.glob("BhavCopy_NSE_FO_*.csv.zip")):
        day = dt.datetime.strptime(p.name.split("_")[6], "%Y%m%d").date()
        with zipfile.ZipFile(p) as z:
            with z.open(z.namelist()[0]) as fh:
                rd = csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8"))
                m = {}
                for rec in rd:
                    if rec["FinInstrmTp"] == "STF":
                        m[(rec["TckrSymb"], rec["XpryDt"])] = int(rec["NewBrdLotQty"])
        lots[day] = (p.name, m)
    ld = sorted(lots)
    for a, b in zip(ld, ld[1:]):
        (na, ma), (nb, mb) = lots[a], lots[b]
        common = set(ma) & set(mb)
        changed = sorted(k for k in common if ma[k] != mb[k])
        print(f"  {a} -> {b}: {len(common)} stock futures contracts in both, lot changed on "
              f"{len(changed)} ({na} -> {nb})")
        for k in changed[:20]:
            print(f"      {k[0]} {k[1]}: {ma[k]} -> {mb[k]}")
    for d in ld:
        name, m = lots[d]
        per_sym = defaultdict(set)
        for (s, x), q in m.items():
            per_sym[s].add(q)
        multi = {s: sorted(q) for s, q in per_sym.items() if len(q) > 1}
        print(f"  {d}: {len(per_sym)} stocks with futures; {len(multi)} carry different lots "
              f"across expiries" + (f", e.g. {dict(list(multi.items())[:5])}" if multi else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
