# FutEq Sentinel report: 2026-10-13

Run `<run-1>` COMPLETED, forecast for 2026-10-14.

Circulars: not tracked for this date (the check log begins on 2026-11-19).

Under review in this run: nothing.

## 1. Refusals

- **row6** refused: missing: Contract_Delta_12102026.csv, positions.csv
- **row7** refused: missing: positions.csv, holders.csv, accounts.csv
- **penalty** refused: row 7 not checked; nothing priced

## 2. Flag disagreements with NSE

None.
7 agreed; 0 not compared.

## 3. Row 6 breaches

Refused: missing: Contract_Delta_12102026.csv, positions.csv.

## 4. Row 7: entity limits

Refused: missing: positions.csv, holders.csv, accounts.csv.

## 5. Tomorrow's ban

Forecast for 2026-10-14: ENTRYCO, STICKYCO.

## 6. Watchlist: the 80-95% band

| scrip | utilisation | state | distance |
|---|---|---|---|
| EDGECO | 94.00% | free | 1.00 pts below the entry; headroom 10,000 shares (NSE: 10,000, within [0, 1)) |
| ENTRYCO | 93.00% | banned | 13.00 pts above the exit; must fall by 130,000 shares |
| FREECO | 91.00% | free | 4.00 pts below the entry; headroom 40,000 shares (NSE: 40,000, within [0, 1)) |
| RELEASECO | 85.00% | free | 10.00 pts below the entry; headroom 100,000 shares (NSE: 100,000, within [0, 1)) |

## 7. Checks passed

Reconciliation against NSE's published headroom: passed.
- 7 rows; 5 headroom residual(s) checked in [0, 1); 2 barred row(s), 2 held above the exit.

## 8. FutEq OI from public data

Scored against the bound [0, 2 x sum(OI x |delta|) + 2 x the extra] (#026). Rounding allowance 5E-9 per share a side.

**Inside the bound: 6 of 7.**
Above the one-side line: 1 of 7.
Breaks, by first cause: above the upper bound 1.

| scrip | published | top | extra | netting share | first cause |
|---|---|---|---|---|---|
| HOLDCO | 700000.0 | 160000.008000000 | 0 | -3.3750 | above the upper bound |

Netting share, 1 - published / (2 x sum(OI x |delta|)): min -3.3750, median 0.5636, max 0.5900 (7 stock-days; 0 with nothing to net).
Lowest five netting shares: HOLDCO -3.3750, FREECO 0.5450, RELEASECO 0.5526, STICKYCO 0.5636, EDGECO 0.5727.
Highest five netting shares: QUIETCO 0.5900, ENTRYCO 0.5773, EDGECO 0.5727, STICKYCO 0.5636, RELEASECO 0.5526.

## 9. Data-quality monitors

Findings: refuse 0, alert 2, notice 0.

**Alert**

| monitor | stock | reason |
|---|---|---|
| item 2, FutEq OI jump | HOLDCO | FutEq OI moved -18.00 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |
| item 2, FutEq OI jump | STICKYCO | FutEq OI moved 15.9900 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |

---

### Audit

- run `<run-1>`, COMPLETED; trade date 2026-10-13; forecast date 2026-10-14
- started <started-1>, finished <finished-1>
- code `c0dec0dec0dec0dec0dec0dec0dec0dec0dec0de`, clean
- rules `<rules-sha256>`
- calendar `<calendar-sha256>`
- assumed rules, used without a citation: mechanics.delta.expiry_day_end_time_stock
- unverified rules, refused: single_stock.intraday_mwpl.asm_trigger
- rules under review, a logged circular open: none
- alert: not configured (no bot token or chat id in .env)
- inputs:
  - `BhavCopy_NSE_FO_0_0_0_20261013_F_0000.csv.zip` `<sha256>`
  - `Contract_Delta_13102026.csv` `<sha256>`
  - `READING.md` `<sha256>`
  - `book.yaml` `<sha256>`
  - `checks.csv` `<sha256>`
  - `combineoi_12102026.zip` `<sha256>`
  - `combineoi_13102026.zip` `<sha256>`
  - `combineoi_history` `<sha256>`
  - `expiries.csv` `<sha256>`
  - `fo_secban_13102026.csv` `<sha256>`
  - `logged.csv` `<sha256>`
  - `monitors.yaml` `<sha256>`
  - `resolved.csv` `<sha256>`
