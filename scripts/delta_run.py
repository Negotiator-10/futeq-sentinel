"""Run the delta harness against NSE's files in data/ and print the full scores (DECISIONS.md #024).

The committed version of the runs behind #024 items 10 and 11, so every figure recorded there
can be reproduced from the repo and the raw files (which are gitignored and listed with their
sha256s in docs/data_manifest.csv).

    python scripts/delta_run.py index   [--day 2026-10-30 ...]   the valuation-time fit + sweep
    python scripts/delta_run.py stocks  [--day ...]              the stock settings (item 11)
    python scripts/delta_run.py implied [--day ...] [--group stock|nse_index|bse_index]
                                                                 vol implied by NSE's delta, per symbol
    python scripts/delta_run.py bse     [--day ...]              the BSE indices, reported, not fitted
    python scripts/delta_run.py desk    [--day ...]              desk_delta() against nse_delta()
                                                                 and against NSE's file (item 13)
    python scripts/delta_run.py attribute [--day ...] [--price close|settlement] [--no-buckets]
                                                                 the Shapley split of the gap
    python scripts/delta_run.py forward [--day ...]              each traded future against S e^(rT)
    python scripts/delta_run.py ivs     [--day ...]              implied vol against N, per contract

Every score prints in full: compared, matched, mismatched, not computable by reason, the bands,
the largest error and its contract, and the groupings. There is no pass mark. `--out FILE`
also writes the text to FILE, which must be under data/ so no run output reaches git.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import itertools
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sentinel.book import Instrument  # noqa: E402
from sentinel.delta_buckets import days_bucket, moneyness_bucket  # noqa: E402
from sentinel.delta_desk import (  # noqa: E402
    describe, desk_population, forward_spread, settlement_differs, summarise,
)
from sentinel.delta_diagnostics import vol_by_symbol, vol_from_delta  # noqa: E402
from sentinel.delta_inputs import ForwardSource, Group, Listing, load_day, load_delta_config  # noqa: E402
from sentinel.delta_score import (  # noqa: E402
    SWITCHES, DeskInputs, Row, Setting, attribute, corner, desk_for, desk_inputs, nse_for, score,
    score_nse,
    time_for,
)
from sentinel.delta_types import NotComputable  # noqa: E402
from sentinel.rules import load_rules  # noqa: E402

DATA = ROOT / "data"
DAYS = (dt.date(2026, 10, 30), dt.date(2026, 11, 3))
AT = dt.time(15, 40)
END_ALT = dt.time(15, 30)


# ================================================================ printing

def print_score(out, title: str, sc) -> None:
    w = out.write
    w(f"\n--- {title}\n")
    w(f"compared {sc.compared}  matched {sc.matched}  mismatched {sc.mismatched}  "
      f"missing {sc.missing}  tolerance {sc.tolerance:g}\n")
    if sc.not_computable:
        w("not computable:\n")
        for (side, reason), n in sc.not_computable.items():
            w(f"  {n:>7}  {side}: {reason}\n")
    if sc.largest:
        err, key = sc.largest
        sym, inst, exp, k = key
        w(f"largest  {err:.3e}  {sym} {inst.value} {exp} {k}\n")
    w("within   " + "  ".join(f"{b:g}: {n}" for b, n in sc.within.items()) + "\n")
    for name, groups in (("group", sc.by_group), ("moneyness", sc.by_moneyness),
                         ("days", sc.by_days)):
        if not groups:
            continue
        w(f"by {name}:\n")
        for k, s in groups.items():
            label = k if isinstance(k, str) else (f"{k[0]} bucket {k[1]}" if isinstance(k, tuple)
                                                  else f"bucket {k}")
            w(f"  {label:<16} n {s.n:>7}  matched {s.matched:>7}  max {s.max_abs:.2e}  "
              f"mean {s.mean_abs:.2e}\n")


def setting_name(s: Setting) -> str:
    end = s.end_time.strftime("%H:%M") if s.end_time else "rule"
    return f"vol {s.vol}, spot {s.spot}, end {end}, valuation {s.valuation:%H:%M}"


# ================================================================ the commands

def cmd_index(day, inputs, config, miy, out) -> None:
    """#024 items 3 and 10: NSE index options, the candidates and every minute of the sweep."""
    chosen = [i for i in inputs if i.group is Group.NSE_INDEX and i.instrument is not Instrument.FUT]
    for t in config.valuation_candidates:
        print_score(out, f"{day} NSE index options, valuation {t:%H:%M}",
                    score_nse(chosen, Setting(t), config=config, minutes_in_year=miy))
    out.write(f"\n--- {day} sweep {config.sweep_from:%H:%M} to {config.sweep_to:%H:%M}\n")
    minute = dt.datetime.combine(day, config.sweep_from)
    while minute.time() <= config.sweep_to:
        sc = score_nse(chosen, Setting(minute.time()), config=config, minutes_in_year=miy)
        out.write(f"  {minute:%H:%M}  matched {sc.matched:>6} of {sc.compared}  "
                  f"max {sc.largest[0]:.2e}\n")
        minute += dt.timedelta(minutes=1)


def _delta(i, setting, miy):
    return nse_for(i, setting, minutes_in_year=miy)


def _moved(pool, a: Setting, b: Setting, tol: float, miy: int):
    """The contracts whose nse_delta() differs by more than tol between settings a and b."""
    keep = []
    for i in pool:
        x, y = _delta(i, a, miy), _delta(i, b, miy)
        if isinstance(x, NotComputable) or isinstance(y, NotComputable):
            continue
        if abs(x - y) > tol:
            keep.append(i)
    return keep


def cmd_stocks(day, inputs, config, miy, out) -> None:
    """#024 item 11: every combination of vol, spot and end time, on the sets that decide each."""
    tol = config.tolerance
    stock_opts = [i for i in inputs if i.group is Group.STOCK and i.instrument is not Instrument.FUT]
    listed = [i for i in stock_opts if i.listing is Listing.NSE_LISTED]
    base = Setting(AT, vol="F")
    has_cm = all("cm_close" in i.spots for i in listed)
    spots = ("fovolt_a", "cm_close") if has_cm else ("fovolt_a",)

    f_ne_n = [i for i in listed if i.vol_f != i.vol_n]
    f_eq_n = [i for i in listed if i.vol_f == i.vol_n]
    vol_deciding = _moved(f_ne_n, base, Setting(AT, vol="N"), tol, miy)
    sets = {
        "all NSE-listed stock options": listed,
        f"vol-deciding: F != N and moved > {tol:g} by the vol": vol_deciding,
        "F = N symbols (spot and end time only)": f_eq_n,
    }
    if has_cm:
        # Which contracts the spot moves depends a little on the vol, so the set is measured
        # under each column (12,277 at F and 12,280 at N on 30 Oct).
        differ = [i for i in listed if i.spots["fovolt_a"] != i.spots["cm_close"]]
        for v in ("F", "N"):
            sets[f"spot-moved at vol {v}: A != CM close and moved > {tol:g} by the spot"] = _moved(
                differ, Setting(AT, vol=v), Setting(AT, spot="cm_close", vol=v), tol, miy)
    out.write(f"\n=== {day} stocks. Options: {len(stock_opts)}; NSE-listed {len(listed)} on "
              f"{len({i.symbol for i in listed})} symbols; F != N on "
              f"{len({i.symbol for i in f_ne_n})} symbols\n")
    for name, pool in sets.items():
        out.write(f"  set: {name}: {len(pool)} options, {len({i.symbol for i in pool})} symbols\n")

    out.write(f"\n=== {day} summary: matched / compared on each set, per setting\n")
    settings = [Setting(AT, spot=s, vol=v, end_time=e)
                for v, s, e in itertools.product(("F", "N"), spots, (AT, END_ALT))]
    scores = {}
    for st in settings:
        scores[st] = {name: score_nse(pool, st, config=config, minutes_in_year=miy)
                      for name, pool in sets.items()}
        row = "  ".join(f"{sc.matched}/{sc.compared}" for sc in scores[st].values())
        out.write(f"  {setting_name(st):<52} {row}\n")
    out.write("  (columns: " + " | ".join(sets) + ")\n")

    for st in settings:
        for name, sc in scores[st].items():
            print_score(out, f"{day} {name}; {setting_name(st)}", sc)

    # The contracts not in the bhavcopy, reported apart and never fitted.
    for listing in (Listing.NSE_EXPIRY_UNLISTED_STRIKE, Listing.OTHER_EXPIRY):
        pool = [i for i in stock_opts if i.listing is listing]
        for st in (Setting(AT, vol="F"), Setting(AT, vol="N")):
            print_score(out, f"{day} stock options, {listing.value} (reported, not fitted); "
                             f"{setting_name(st)}",
                        score_nse(pool, st, config=config, minutes_in_year=miy))


def cmd_implied(day, inputs, config, miy, out, group: Group, listing: Listing | None) -> None:
    """The vol at which nse_delta() gives NSE's delta, per symbol, with the other inputs held at
    the setting: spot column A, the group's end time, valuation 15:40 (#024 item 10)."""
    setting = Setting(AT)
    pairs, refused = [], {}
    pool = [i for i in inputs if i.group is group and i.instrument is not Instrument.FUT
            and (listing is None or i.listing is listing)]
    for i in pool:
        try:
            v = vol_from_delta(i.instrument, delta=i.nse_factor, spot=i.spots["fovolt_a"],
                               strike=float(i.strike), rate=i.rate,
                               t=time_for(i, setting, minutes_in_year=miy))
        except NotComputable as nc:
            refused[nc.reason] = refused.get(nc.reason, 0) + 1
            continue
        # Near-zero deltas carry NSE's 8-decimal rounding as a large vol error; keep 0.05-0.95.
        n_d1 = i.nse_factor if i.instrument is Instrument.CE else i.nse_factor + 1
        if 0.05 <= n_d1 <= 0.95:
            pairs.append((i.symbol, v))
        else:
            refused["N(d1) outside 0.05 to 0.95"] = refused.get("N(d1) outside 0.05 to 0.95", 0) + 1
    vols = {i.symbol: (i.vol_f, i.vol_n) for i in pool}
    by = vol_by_symbol(pairs)
    out.write(f"\n=== {day} vol implied by NSE's delta: {group.value}"
              f"{', ' + listing.value if listing else ''}; {setting_name(setting)}\n")
    out.write(f"  inverted {len(pairs)} of {len(pool)} options; not used: "
              + ", ".join(f"{r} {n}" for r, n in sorted(refused.items())) + "\n")
    near_f = near_n = near_both = neither = 0
    out.write(f"  {'symbol':<12}{'n':>5} {'median':>12} {'spread':>10} {'F':>12} {'N':>12} "
              f"{'med-F':>10} {'med-N':>10}\n")
    for s, (n, med, lo, hi) in by.items():
        f, nn = vols[s]
        df, dn = med - f, med - nn
        close_f, close_n = abs(df) <= 1e-7, abs(dn) <= 1e-7
        near_both += close_f and close_n
        near_f += close_f and not close_n
        near_n += close_n and not close_f
        neither += not (close_f or close_n)
        out.write(f"  {s:<12}{n:>5} {med:>12.8f} {hi - lo:>10.2e} {f:>12.8f} {nn:>12.8f} "
                  f"{df:>10.2e} {dn:>10.2e}\n")
    out.write(f"  symbols whose median is within 1e-7 of: F only {near_f}, N only {near_n}, "
              f"both (F = N) {near_both}, neither {neither}\n")


def cmd_bse(day, inputs, config, miy, out) -> None:
    """The BSE indices (#024 item 9): declared, unverified, reported as their own group."""
    chosen = [i for i in inputs if i.group is Group.BSE_INDEX and i.instrument is not Instrument.FUT]
    for st in (Setting(AT), Setting(AT, vol="F"), Setting(dt.time(15, 30))):
        print_score(out, f"{day} BSE index options (reported, not fitted); {setting_name(st)}",
                    score_nse(chosen, st, config=config, minutes_in_year=miy))


def _legend(config, out) -> None:
    m, d = config.moneyness_edges, config.days_to_expiry_edges
    out.write("  buckets: moneyness K/S " + ", ".join(
        f"{i} [{lo}, {hi})" for i, (lo, hi) in enumerate(zip((0, *m), (*m, "inf")))) + "\n")
    out.write("           days " + ", ".join(
        f"{i} ({lo}, {hi}]" for i, (lo, hi) in enumerate(zip((0, *d), (*d, "inf")))) + "\n")


def _population(day, inputs, out):
    pop, excluded = desk_population(inputs)
    out.write(f"\n=== {day} desk population: {len(pop)} traded NSE-listed options "
              f"(NSE indices {sum(i.group is Group.NSE_INDEX for i in pop)}, "
              f"stocks {sum(i.group is Group.STOCK for i in pop)})\n")
    for reason, n in sorted(excluded.items(), key=lambda kv: -kv[1]):
        out.write(f"  left out {n:>7}  {reason}\n")
    for g in (Group.NSE_INDEX, Group.STOCK):
        differs, compared = settlement_differs(i for i in pop if i.group is g)
        out.write(f"  {g.value}: SttlmPric != ClsPric on {differs} of {compared} traded rows\n")
    by_source = {}
    for i in pop:
        name = i.forward_source.value if isinstance(i.forward_source, ForwardSource) else "unknown"
        by_source[name] = by_source.get(name, 0) + 1
    out.write("  forward source: " + ", ".join(f"{k} {v}" for k, v in sorted(by_source.items()))
              + "\n")
    return pop


def cmd_desk(day, inputs, config, miy, out) -> None:
    """#024 items 5 and 13: desk_delta() against nse_delta() and against NSE's file, on the
    traded NSE-listed options, at both traded prices, the close first."""
    setting = Setting(AT)
    pop = _population(day, inputs, out)
    _legend(config, out)
    kw = dict(tolerance=config.tolerance, bands=config.bands,
              moneyness_edges=config.moneyness_edges, days_edges=config.days_to_expiry_edges)
    nse = {i.key: nse_for(i, setting, minutes_in_year=miy) for i in pop}
    print_score(out, f"{day} control: nse_delta() against NSE's file, same population",
                score([Row(i, nse[i.key], i.nse_factor, i.spots["fovolt_a"]) for i in pop], **kw))
    for price in ("close", "settlement"):
        desk = {i.key: desk_for(i, setting, minutes_in_year=miy, price=price) for i in pop}
        against_nse = [Row(i, desk[i.key], nse[i.key], i.spots["fovolt_a"]) for i in pop]
        against_file = [Row(i, desk[i.key], i.nse_factor, i.spots["fovolt_a"]) for i in pop]
        print_score(out, f"{day} desk_delta() ({price}) against nse_delta()", score(against_nse, **kw))
        print_score(out, f"{day} desk_delta() ({price}) against NSE's file", score(against_file, **kw))
        for source in ForwardSource:
            rows = [r for r in against_nse if r.input.forward_source is source]
            if rows:
                print_score(out, f"{day} desk_delta() ({price}) against nse_delta(); forward "
                                 f"source {source.value}", score(rows, **kw))


def _cells(items, config):
    """(split, label, option type) -> attributions. Calls and puts are always apart (#024 item 13)."""
    cells: dict[tuple[str, str, str], list] = {}
    for inp, d, a in items:
        kind = inp.instrument.value
        keys = [("all", "all", kind),
                ("forward source", d.forward_source.value, kind),
                ("group", inp.group.value, kind)]
        if config is not None:
            keys += [("moneyness", f"bucket {moneyness_bucket(inp.strike, d.spot, config.moneyness_edges)}", kind),
                     ("days", f"bucket {days_bucket((inp.expiry - inp.trade_date).days, config.days_to_expiry_edges)}", kind)]
        for k in keys:
            cells.setdefault(k, []).append(a)
    return cells


def _print_summary(out, title: str, s) -> None:
    w = out.write
    w(f"\n  [{title}]  n {s.n}\n")
    w(f"    {'':<18}{'mean signed':>13}{'mean |.|':>13}{'median':>13}{'proportion':>12}\n")

    def line(name, t, prop=None):
        p = f"{prop:>11.1%}" if prop is not None else ""
        w(f"    {name:<18}{t[0]:>13.3e}{t[1]:>13.3e}{t[2]:>13.3e} {p}\n")

    line("gap", s.gap)
    for sw in SWITCHES:
        line(f"share {sw}", s.shares[sw], s.proportions[sw] if s.proportions else None)
    for sw in SWITCHES:
        line(f"solo {sw}", s.solo[sw])
    line("interaction", s.interaction)
    if s.proportions is None:
        w("    proportions: none, every share is zero\n")


def cmd_attribute(day, inputs, config, miy, out, price: str, buckets: bool) -> None:
    """#024 items 8 and 13: the gap desk_delta() - nse_delta() split by Shapley, per contract,
    then summarised per cell, each cell one option type."""
    setting = Setting(AT)
    pop = _population(day, inputs, out)
    items, refused = [], {}
    anchor = 0.0
    for i in pop:
        d = desk_inputs(i, setting, minutes_in_year=miy, price=price)
        if isinstance(d, NotComputable):
            refused[d.reason] = refused.get(d.reason, 0) + 1
            continue
        # #024 item 8's anchor: the all-off corner is NSE's method, on every contract.
        anchor = max(anchor, abs(corner(d, frozenset()) - nse_for(i, setting, minutes_in_year=miy)))
        items.append((i, d, attribute(i.key, d)))
    out.write(f"\n=== {day} attribution ({price}): {len(items)} of {len(pop)} attributed; "
              f"shares add up to the gap on every one (checked by attribute())\n")
    out.write(f"  anchor: largest |all-off corner - nse_delta()| {anchor:.2e}\n")
    for reason, n in sorted(refused.items(), key=lambda kv: -kv[1]):
        out.write(f"  not attributed {n:>6}  {reason}\n")
    if buckets:
        _legend(config, out)
    for (split, label, kind), attrs in sorted(_cells(items, config if buckets else None).items(),
                                              key=lambda kv: (_SPLIT_ORDER[kv[0][0]], kv[0][1], kv[0][2])):
        _print_summary(out, f"{day} {price}; {split} = {label}; {kind}", summarise(attrs))


_SPLIT_ORDER = {"all": 0, "forward source": 1, "group": 2, "moneyness": 3, "days": 4}


def _desk_items(pop, setting, miy, price="close"):
    items, refused = [], {}
    for i in pop:
        d = desk_inputs(i, setting, minutes_in_year=miy, price=price)
        if isinstance(d, NotComputable):
            refused[d.reason] = refused.get(d.reason, 0) + 1
        else:
            items.append((i, d))
    return items, refused


def _described(out, label: str, values, scale: float = 1.0, unit: str = "") -> None:
    s = describe(v * scale for v in values)
    out.write(f"  {label:<34} n {s.n:>5}  below 0 {s.below_zero:>5}  median {s.median:>9.3f}{unit}  "
              f"p10 {s.p10:>9.3f}  p90 {s.p90:>9.3f}  range [{s.low:.3f}, {s.high:.3f}]\n")


def cmd_forward(day, inputs, config, miy, out) -> None:
    """Reading 2 (16 Nov): each traded future's close against the carry forward S e^(rT), one row
    per symbol and expiry. Spread in basis points of carry; rate gap = ln(F/S)/T - repo, in %."""
    setting = Setting(AT)
    pop = _population(day, inputs, out)
    futures = {}
    for i in pop:
        if i.forward_source is ForwardSource.FUTURE:
            futures.setdefault((i.symbol, i.expiry), i)
    rows = []
    for (symbol, expiry), i in sorted(futures.items()):
        t = time_for(i, setting, minutes_in_year=miy)
        spot = i.spots["fovolt_a"]
        d = DeskInputs(kind=i.instrument, strike=float(i.strike), t=t, rate=i.rate, spot=spot,
                       hist_vol=1.0, carry_forward=spot * math.exp(i.rate * t),
                       market_forward=i.futures_close, implied_vol=1.0,
                       forward_source=ForwardSource.FUTURE)
        rel, gap = forward_spread(d)
        rows.append((i.group, symbol, expiry, (expiry - day).days, t, spot, i.futures_close,
                     d.carry_forward, rel, gap))
    out.write(f"\n=== {day} futures against carry: {len(rows)} traded futures that set a forward "
              f"(symbol x expiry); spread in bp of carry, rate gap in % a year\n")
    for g in (Group.NSE_INDEX, Group.STOCK):
        rs = [r for r in rows if r[0] is g]
        if not rs:
            continue
        _described(out, f"{g.value}: spread bp", [r[8] for r in rs], 1e4)
        _described(out, f"{g.value}: rate gap %", [r[9] for r in rs], 100)
        for b in range(len(config.days_to_expiry_edges) + 1):
            rb = [r for r in rs if days_bucket(r[3], config.days_to_expiry_edges) == b]
            if rb:
                _described(out, f"{g.value}: days bucket {b}: spread bp", [r[8] for r in rb], 1e4)
                _described(out, f"{g.value}: days bucket {b}: rate gap %", [r[9] for r in rb], 100)
        # Yield or offset: across one symbol's expiries, a yield-like cause makes the spread grow
        # with T (the rate gap holds); a fixed price offset keeps the spread (the rate gap shrinks).
        by_symbol = {}
        for r in rs:
            by_symbol.setdefault(r[1], []).append(r)
        pairs = [(sorted(v, key=lambda r: r[4])[0], sorted(v, key=lambda r: r[4])[-1])
                 for v in by_symbol.values() if len(v) > 1]
        if pairs:
            _described(out, f"{g.value}: far/near T ratio", [f[4] / n[4] for n, f in pairs])
            _described(out, f"{g.value}: far/near spread ratio",
                       [f[8] / n[8] for n, f in pairs if n[8] != 0])
            _described(out, f"{g.value}: far-near rate gap %", [(f[9] - n[9]) for n, f in pairs], 100)
            same = sum(1 for v in by_symbol.values() if len({r[8] < 0 for r in v}) == 1)
            out.write(f"  {g.value}: {len(by_symbol)} symbols, {same} with every expiry on one side "
                      f"of carry, {sum(1 for v in by_symbol.values() if all(r[8] < 0 for r in v))} "
                      f"with every expiry below\n")
    out.write(f"\n  {'group':<10}{'symbol':<12}{'expiry':<12}{'days':>5}{'spot':>12}{'future':>12}"
              f"{'carry':>12}{'spread bp':>11}{'rate gap %':>11}\n")
    for g, symbol, expiry, days, _, spot, fut, carry, rel, gap in rows:
        out.write(f"  {g.value:<10}{symbol:<12}{str(expiry):<12}{days:>5}{spot:>12.2f}{fut:>12.2f}"
                  f"{carry:>12.2f}{rel * 1e4:>11.2f}{gap * 100:>11.3f}\n")


def cmd_ivs(day, inputs, config, miy, out) -> None:
    """Reading 3 (16 Nov): the implied vol the desk solved (close, market forward) against the
    historical vol nse_delta() uses (rule: N), per contract, by group, option type and moneyness."""
    setting = Setting(AT)
    pop = _population(day, inputs, out)
    items, refused = _desk_items(pop, setting, miy)
    out.write(f"\n=== {day} implied vol - N, in vol points (0.01 = 1 point): {len(items)} of "
              f"{len(pop)} solved; refused: "
              + ", ".join(f"{r} {n}" for r, n in refused.items()) + "\n")
    _legend(config, out)
    cells = {}
    for i, d in items:
        b = moneyness_bucket(i.strike, d.spot, config.moneyness_edges)
        for k in ((i.group.value, i.instrument.value, "all"),
                  (i.group.value, i.instrument.value, f"moneyness {b}")):
            cells.setdefault(k, []).append(d.implied_vol - d.hist_vol)
    _described(out, "all", [d.implied_vol - d.hist_vol for _, d in items], 100)
    for (g, kind, cell), diffs in sorted(cells.items()):
        _described(out, f"{g} {kind} {cell}", diffs, 100)


# ================================================================ main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", choices=("index", "stocks", "implied", "bse", "desk", "attribute",
                                        "forward", "ivs"))
    ap.add_argument("--price", choices=("close", "settlement"), default="close",
                    help="attribute only: the traded price implied vol inverts")
    ap.add_argument("--no-buckets", action="store_true",
                    help="attribute only: leave out the moneyness and days splits")
    ap.add_argument("--day", action="append", type=dt.date.fromisoformat,
                    help="a trade date (repeatable); default 2026-10-30 and 2026-11-03")
    ap.add_argument("--group", choices=[g.value for g in Group], default="stock")
    ap.add_argument("--listing", choices=[x.name.lower() for x in Listing], default=None,
                    help="implied only: restrict to one listing")
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path, help="also write the text here; must be under data/")
    args = ap.parse_args(argv)

    if args.out is not None:
        out_path = args.out.resolve()
        if DATA.resolve() not in out_path.parents:
            ap.error(f"--out must be under {DATA} (gitignored), not {args.out}")

    config = load_delta_config()
    rules = load_rules(warn=False)
    miy = rules.value("mechanics.delta.minutes_in_year")
    buf = io.StringIO()

    class Tee:
        def write(self, text):
            sys.stdout.write(text)
            buf.write(text)

    out = Tee()
    for day in args.day or DAYS:
        inputs = load_day(day, data_dir=args.data, rules=rules, config=config)
        if args.command == "index":
            cmd_index(day, inputs, config, miy, out)
        elif args.command == "stocks":
            cmd_stocks(day, inputs, config, miy, out)
        elif args.command == "implied":
            listing = Listing[args.listing.upper()] if args.listing else None
            cmd_implied(day, inputs, config, miy, out, Group(args.group), listing)
        elif args.command == "desk":
            cmd_desk(day, inputs, config, miy, out)
        elif args.command == "forward":
            cmd_forward(day, inputs, config, miy, out)
        elif args.command == "ivs":
            cmd_ivs(day, inputs, config, miy, out)
        elif args.command == "attribute":
            cmd_attribute(day, inputs, config, miy, out, args.price, not args.no_buckets)
        else:
            cmd_bse(day, inputs, config, miy, out)
        sys.stdout.flush()
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(buf.getvalue(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
