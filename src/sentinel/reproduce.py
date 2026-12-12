"""Are two replays the same? (#035 items 13 to 16)

A replay folder holds `store/sentinel.sqlite` and `reports/`. Two folders are the same when:

* **every stored table** holds the same rows, compared sorted, without the columns that must
  differ between runs: the run ids (`run_id`, `superseded_by`) and the times (every `*_at`).
  Everything else is compared, the run log's code version, dirty flag, outcome, reason and
  input, rules and calendar checksums included;
* **every report**, Markdown and HTML, is the same text once each folder's own run ids and times,
  read back from its own store, are swapped for placeholders: exact values, never a pattern
  that could hide a real difference (the #034 golden-file method).

Never compared: the SQLite file's bytes, whose page layout can differ when the rows do not.

Two empty folders are not "the same": a comparison with nothing in it would always pass.

Written by Claude to Chintamani's decisions in #035, tests first (tests/test_reproduce.py).
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROBE = "sentinel"
_VOLATILE_NAMES = {"run_id", "superseded_by"}


@dataclass(frozen=True)
class Difference:
    where: str        # "store: <table>", "report: <file>", "reports", "store" or "nothing to compare"
    detail: str


def is_volatile(column: str) -> bool:
    """A run id or a time: the only columns two replays may differ in."""
    return column in _VOLATILE_NAMES or column.endswith("_at")


def store_of(folder: Path) -> Path:
    return Path(folder) / "store" / "sentinel.sqlite"


def _connect(store: Path) -> sqlite3.Connection:
    """Read-only, so a comparison can never change what it compares."""
    return sqlite3.connect(f"{Path(store).resolve().as_uri()}?mode=ro", uri=True)


def _row_key(row: tuple) -> tuple:
    return tuple((v is None, type(v).__name__, "" if v is None else v) for v in row)


def dump_store(store: Path) -> dict[str, tuple[tuple[str, ...], list[tuple]]]:
    """Each table's kept columns and its rows, sorted, without the volatile columns."""
    conn = _connect(store)
    try:
        tables = [t for (t,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name")]
        out: dict[str, tuple[tuple[str, ...], list[tuple]]] = {}
        for table in tables:
            cols = tuple(c[1] for c in conn.execute(f'PRAGMA table_info("{table}")')
                         if not is_volatile(c[1]))
            select = ", ".join(f'"{c}"' for c in cols)
            rows = [tuple(r) for r in conn.execute(f'SELECT {select} FROM "{table}"')]
            out[table] = (cols, sorted(rows, key=_row_key))
        return out
    finally:
        conn.close()


def swaps(store: Path) -> list[tuple[str, str]]:
    """This store's own run ids and times, each with its placeholder: full run ids first, then
    their 8-character prefixes as the report prints them, then every time. Run ids are numbered
    in date order, so the same run has the same number in two replays; every time becomes the
    same "<time>", because two times can fall in the same second and a numbered placeholder
    would then depend on which was swapped first."""
    conn = _connect(store)
    try:
        run_ids = [r for (r,) in conn.execute(
            "SELECT run_id FROM run_log ORDER BY trade_date, started_at")]
        times: set[str] = set()
        for (table,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
            for col in (c[1] for c in conn.execute(f'PRAGMA table_info("{table}")')
                        if c[1].endswith("_at")):
                times.update(v for (v,) in conn.execute(f'SELECT DISTINCT "{col}" FROM "{table}"')
                             if v)
    finally:
        conn.close()
    pairs = [(rid, f"<run-{i}>") for i, rid in enumerate(run_ids, 1)]
    pairs += [(rid[:8], f"<run-{i}>") for i, rid in enumerate(run_ids, 1)]
    pairs += [(t, "<time>") for t in sorted(times, key=len, reverse=True)]
    return pairs


def normalise(text: str, pairs: list[tuple[str, str]]) -> str:
    for old, new in pairs:
        text = text.replace(old, new)
    return text


def _first_difference(xs: list, ys: list) -> tuple[int, object, object]:
    for i, (x, y) in enumerate(zip(xs, ys)):
        if x != y:
            return i, x, y
    i = min(len(xs), len(ys))
    return i, (xs[i] if i < len(xs) else "<none>"), (ys[i] if i < len(ys) else "<none>")


def _compare_stores(sa: Path, sb: Path) -> list[Difference]:
    da, db = dump_store(sa), dump_store(sb)
    if not any(rows for _cols, rows in da.values()):
        return [Difference("nothing to compare", f"{sa} holds no rows")]
    found: list[Difference] = []
    for table in sorted(set(da) | set(db)):
        if table not in da or table not in db:
            found.append(Difference(f"store: {table}", "the table is in one store only"))
            continue
        (ca, ra), (cb, rb) = da[table], db[table]
        if ca != cb:
            found.append(Difference(f"store: {table}", f"columns {ca} and {cb}"))
        elif ra != rb:
            i, x, y = _first_difference(ra, rb)
            found.append(Difference(f"store: {table}", f"{len(ra)} and {len(rb)} rows; first "
                                                       f"difference at sorted row {i + 1}: "
                                                       f"{x!r} / {y!r}"))
    return found


def _compare_reports(a: Path, b: Path) -> list[Difference]:
    ra, rb = Path(a) / "reports", Path(b) / "reports"
    names_a = {p.name for p in ra.iterdir()} if ra.is_dir() else set()
    names_b = {p.name for p in rb.iterdir()} if rb.is_dir() else set()
    found: list[Difference] = []
    if names_a != names_b:
        found.append(Difference("reports", f"only in {a}: {sorted(names_a - names_b)}; "
                                           f"only in {b}: {sorted(names_b - names_a)}"))
    pa, pb = swaps(store_of(a)), swaps(store_of(b))
    for name in sorted(names_a & names_b):
        ta = normalise((ra / name).read_bytes().decode("utf-8"), pa)
        tb = normalise((rb / name).read_bytes().decode("utf-8"), pb)
        if ta != tb:
            i, x, y = _first_difference(ta.split("\n"), tb.split("\n"))
            found.append(Difference(f"report: {name}", f"line {i + 1}: {x!r} / {y!r}"))
    return found


def compare(a: Path, b: Path) -> list[Difference]:
    """Every difference between replay folders `a` and `b`; an empty list means the same."""
    sa, sb = store_of(a), store_of(b)
    if not sa.is_file() and not sb.is_file():
        return [Difference("nothing to compare", f"no store in {a} or in {b}")]
    if not sa.is_file() or not sb.is_file():
        return [Difference("store", f"a store in only one of {a} and {b}")]
    found = _compare_stores(sa, sb)
    if found and found[0].where == "nothing to compare":
        return found
    return found + _compare_reports(a, b)


def planted_control(a: Path, b: Path, scratch: Path) -> list[str]:
    """Copy `b` to `scratch`, change one stored value and one report line, and check that
    compare() finds exactly those two. Returns the problems; empty means the check can fail and
    names what changed. The copy is removed either way (#035 item 15)."""
    shutil.copytree(b, scratch)
    try:
        conn = sqlite3.connect(store_of(scratch))
        with conn:
            changed = conn.execute(
                "UPDATE measurement SET symbol = symbol || '~planted' WHERE (isin, trade_date) = "
                "(SELECT isin, trade_date FROM measurement ORDER BY isin, trade_date LIMIT 1)"
            ).rowcount
        conn.close()
        pages = sorted((Path(scratch) / "reports").glob("*.md"))
        if changed != 1 or not pages:
            return ["the planted control found nothing to plant: no measurement row or no report"]
        lines = pages[0].read_bytes().decode("utf-8").split("\n")
        lines[0] += " (planted)"
        pages[0].write_bytes("\n".join(lines).encode("utf-8"))
        want = sorted(["store: measurement", f"report: {pages[0].name}"])
        got = sorted(d.where for d in compare(a, scratch))
        if got != want:
            return [f"the check cannot fail as it should: planted {want}, it found {got}"]
        return []
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------- processes

def _env(seed: int) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = str(seed)
    return env


def replay_process(cmd: list[str], seed: int, cwd: Path) -> int:
    """Run `cmd` in a process of its own with PYTHONHASHSEED=seed, and return its exit code.
    Never with `-I` or `-E`: both make Python ignore PYTHONHASHSEED (#035 item 14)."""
    if "-I" in cmd or "-E" in cmd:
        raise ValueError("-I and -E make Python ignore PYTHONHASHSEED")
    return subprocess.run(cmd, cwd=cwd, env=_env(seed)).returncode


def hash_of_probe(seed: int) -> int:
    """hash(PROBE) in a fresh process with PYTHONHASHSEED=seed: two seeds that give the same
    value would make the two-process comparison prove nothing."""
    done = subprocess.run([sys.executable, "-c", f"print(hash({PROBE!r}))"],
                          capture_output=True, text=True, env=_env(seed), check=True)
    return int(done.stdout.strip())
