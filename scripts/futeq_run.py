"""Score combineoi's published FutEq OI against the bound from NSE's public files (#026).

For each day: the F&O bhavcopy's open interest, joined to that day's Contract_Delta, through
side_sums() and score_stock_day() (Chintamani's, futeq.py), against combineoi. Prints to the
terminal; writes nothing.

    python scripts/futeq_run.py [--data DIR] [--day DDMMYYYY ...]

The days default to the two with all three files on disk, 30 Oct and 3 Nov 2026.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sentinel.book import load_delta_factors  # noqa: E402
from sentinel.delta_types import NotComputable  # noqa: E402
from sentinel.futeq import score_stock_day, side_sums  # noqa: E402
from sentinel.futeq_join import rounding_allowance, stock_contracts  # noqa: E402
from sentinel.parsers import parse_fo_bhavcopy, parse_mwpl_file  # noqa: E402


def nearest_rank(sorted_values: list[Decimal], q: float) -> Decimal:
    i = max(0, min(len(sorted_values) - 1, round(q * (len(sorted_values) - 1))))
    return sorted_values[i]


def run_day(data: Path, dmy: str) -> None:
    day = dt.datetime.strptime(dmy, "%d%m%Y").date()
    names = (f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip", f"Contract_Delta_{dmy}.csv",
             f"combineoi_{dmy}.zip")
    bhav_path, delta_path, combineoi_path = (data / n for n in names)
    factors = load_delta_factors(delta_path)
    allowance = rounding_allowance(factors)
    joined = stock_contracts(parse_fo_bhavcopy(bhav_path), factors)
    published = {r.symbol: r for r in parse_mwpl_file(combineoi_path)}

    print(f"\n=== {day:%d %b %Y}: {', '.join(names)}")
    print(f"rounding allowance {allowance} per share a side (coarsest printed delta)")
    only_c, only_b = sorted(set(published) - set(joined)), sorted(set(joined) - set(published))
    print(f"stocks: combineoi {len(published)}, bhavcopy {len(joined)}; "
          f"only in combineoi {only_c or 'none'}; only in bhavcopy {only_b or 'none'}")

    scores, refused = {}, Counter()
    for symbol in sorted(set(published) & set(joined)):
        contracts = joined[symbol]
        if isinstance(contracts, NotComputable):
            refused[contracts.reason] += 1
            print(f"  not computable: {contracts.detail}")
            continue
        row = published[symbol]
        scores[symbol] = score_stock_day(row.futeq_oi, side_sums(contracts),
                                         published_oi=row.notional_oi, allowance=allowance)
    print(f"scored {len(scores)}; not computable {sum(refused.values())} {dict(refused) or ''}")

    inside = [s for s, sc in scores.items() if sc.inside]
    print(f"INSIDE THE BOUND: {len(inside)} of {len(scores)}")
    breaks = {s: sc for s, sc in scores.items() if not sc.inside}
    print(f"breaks by first cause: {dict(Counter(sc.cause for sc in breaks.values())) or 'none'}")
    for s, sc in sorted(breaks.items()):
        extra = published[s].notional_oi - side_sums(joined[s]).open_interest
        print(f"  {s}: published {sc.published}, top {sc.upper}, extra {extra}, "
              f"netting share {sc.netting_share}, first cause {sc.cause}")

    above = sorted(s for s, sc in scores.items() if sc.above_one_side)
    print(f"ABOVE THE ONE-SIDE LINE: {len(above)} of {len(scores)}")

    shares = sorted(sc.netting_share for sc in scores.values()
                    if not isinstance(sc.netting_share, NotComputable))
    no_share = len(scores) - len(shares)
    if shares:
        qs = [("min", 0), ("p10", .1), ("p25", .25), ("median", .5), ("p75", .75),
              ("p90", .9), ("max", 1)]
        print("NETTING SHARE, 1 - published / (2 x sum(OI x |delta|)), over "
              f"{len(shares)} stock-days ({no_share} not computable):")
        print("  " + ", ".join(f"{k} {nearest_rank(shares, q):.4f}" for k, q in qs))
        ranked = sorted((sc.netting_share, s) for s, sc in scores.items()
                        if not isinstance(sc.netting_share, NotComputable))
        print("  lowest 5: " + ", ".join(f"{s} {v:.4f}" for v, s in ranked[:5]))
        print("  highest 5: " + ", ".join(f"{s} {v:.4f}" for v, s in ranked[-5:]))

    widened = [s for s in scores if published[s].notional_oi > side_sums(joined[s]).open_interest]
    print(f"stocks with a positive extra: {len(widened)}, "
          f"inside {sum(scores[s].inside for s in widened)}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--day", nargs="+", default=["30102026", "03112026"])
    args = ap.parse_args(argv)
    for dmy in args.day:
        run_day(args.data, dmy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
