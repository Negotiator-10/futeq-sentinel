"""The reproducibility check (#035 items 13 to 16), on the synthetic window, so CI runs it.

    item 13  compared: every stored table without its run ids and times; the run log on every
             other field, the code version, dirty flag and checksums included; each report's
             Markdown and HTML after its own run's exact run ids and times are swapped for
             placeholders. Never compared: the SQLite file's bytes
    item 14  two replays in two processes, with different PYTHONHASHSEED values
    item 15  each check with a planted control that must fail, naming what it changed
    item 16  the real-year script refuses a dirty tree

The synthetic data is built once and both processes read the same files: the test zips carry
the time they were written, so building twice would change the input checksums, which must be
equal, not hidden.

Written by Claude, tests first, to Chintamani's decisions in #035.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

from sentinel import reproduce as rx
from tests.test_runner import synthetic_paths

REPO = Path(__file__).resolve().parents[1]
FIRST, LAST = "2026-10-12", "2026-10-14"
VOLATILE = {"run_id", "superseded_by", "written_at", "recorded_at", "started_at", "finished_at"}


def _child(paths_json: Path, out: Path, seed: int) -> int:
    return rx.replay_process([sys.executable, "-m", "tests.replay_child", str(paths_json),
                              FIRST, LAST, str(out)], seed, REPO)


@pytest.fixture(scope="module")
def two(tmp_path_factory):
    """The synthetic window replayed twice, in two processes, hash seeds 1 and 2."""
    tmp = tmp_path_factory.mktemp("repro")
    (tmp / "base").mkdir()
    base = synthetic_paths(tmp / "base")
    base = dataclasses.replace(base, store=tmp / "live" / "sentinel.sqlite",
                               lock=tmp / "live" / "runner.lock")
    spec = tmp / "paths.json"
    spec.write_text(json.dumps({f.name: None if getattr(base, f.name) is None
                                else str(getattr(base, f.name))
                                for f in dataclasses.fields(base)}), encoding="utf-8")
    a, b = tmp / "a", tmp / "b"
    assert _child(spec, a, 1) == 0
    assert _child(spec, b, 2) == 0
    return a, b


def copy_of(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst


def store_of(folder: Path) -> Path:
    return folder / "store" / "sentinel.sqlite"


def execute(folder: Path, sql: str) -> None:
    conn = sqlite3.connect(store_of(folder))
    with conn:
        conn.execute(sql)
    conn.close()


# -- the two processes really differ -------------------------------------------------------


def test_the_two_processes_hashed_strings_differently(two):
    a, b = two
    assert (a / "hash.txt").read_text() != (b / "hash.txt").read_text()


def test_each_process_ran_with_the_seed_it_was_given(two):
    """Not only different: unset, each process would pick a random seed and differ anyway."""
    a, b = two
    assert int((a / "hash.txt").read_text()) == rx.hash_of_probe(1)
    assert int((b / "hash.txt").read_text()) == rx.hash_of_probe(2)


def test_the_probe_sees_the_seed():
    assert rx.hash_of_probe(1) != rx.hash_of_probe(2)
    assert rx.hash_of_probe(1) == rx.hash_of_probe(1)


@pytest.mark.parametrize("flag", ["-I", "-E"])
def test_a_process_that_would_ignore_the_seed_is_refused(flag):
    with pytest.raises(ValueError, match="PYTHONHASHSEED"):
        rx.replay_process([sys.executable, flag, "-c", "pass"], 1, REPO)


# -- the comparison ------------------------------------------------------------------------


def test_two_replays_in_two_processes_are_the_same(two):
    assert rx.compare(*two) == []


def test_there_is_something_to_compare(two):
    a, _ = two
    dump = rx.dump_store(store_of(a))
    assert len(dump["measurement"][1]) > 0 and len(dump["run_log"][1]) == 3
    assert sorted(p.name for p in (a / "reports").iterdir()) == [
        f"2026-10-1{d}.{ext}" for d in (2, 3, 4) for ext in ("html", "md")]


def test_the_raw_reports_differ_so_the_swaps_do_real_work(two):
    a, b = two
    name = "2026-10-13.md"
    raw_a, raw_b = ((f / "reports" / name).read_text(encoding="utf-8") for f in (a, b))
    assert raw_a != raw_b
    assert rx.normalise(raw_a, rx.swaps(store_of(a))) == rx.normalise(raw_b, rx.swaps(store_of(b)))


def test_the_columns_left_out_are_exactly_the_run_ids_and_times(two):
    a, _ = two
    conn = sqlite3.connect(store_of(a))
    columns = {c[1] for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
               for c in conn.execute(f"PRAGMA table_info({t})")}
    conn.close()
    assert {c for c in columns if rx.is_volatile(c)} == VOLATILE
    for kept in ("code_version", "dirty", "input_checksums", "rules_checksum", "outcome"):
        assert not rx.is_volatile(kept)


# A NULL, an int and a float in one column; the key (k, v) never NULL, as WITHOUT ROWID needs.
ROWS = [("B", 2, "z"), ("A", 1, "x"), ("A", None, "y"), ("C", 1.5, "u"), ("A", 1, "w")]


def _store_with(path: Path, rows: list[tuple]) -> Path:
    """A rowid table, whose SELECT order is insertion order, and a WITHOUT ROWID table, whose
    order is its key's: the sort must make both independent of the order rows arrived in."""
    store = path / "store" / "sentinel.sqlite"
    store.parent.mkdir(parents=True)
    conn = sqlite3.connect(store)
    with conn:
        conn.execute("CREATE TABLE plain (k TEXT, n, v, run_id TEXT, written_at TEXT)")
        conn.execute("CREATE TABLE keyed (k TEXT, n, v, PRIMARY KEY (k, v)) WITHOUT ROWID")
        for i, row in enumerate(rows):
            conn.execute("INSERT INTO plain VALUES (?, ?, ?, ?, ?)", (*row, f"run{i}", f"t{i}"))
            conn.execute("INSERT INTO keyed VALUES (?, ?, ?)", row)
    conn.close()
    return store


def test_the_same_rows_in_any_insertion_order_dump_the_same(tmp_path):
    """Two processes can write the same rows in a different order (a set's order, #035 item
    14); the dump is sorted, so that alone is never a difference."""
    one = _store_with(tmp_path / "one", ROWS)
    other = _store_with(tmp_path / "other", list(reversed(ROWS)))
    conn = sqlite3.connect(one)
    assert [r[0] for r in conn.execute("SELECT k FROM plain")] == ["B", "A", "A", "C", "A"]
    conn.close()                                       # the raw order really does differ
    assert rx.dump_store(one) == rx.dump_store(other)
    cols, rows = rx.dump_store(one)["plain"]
    assert cols == ("k", "n", "v") and len(rows) == len(ROWS)


def test_the_swaps_use_the_stores_exact_values_only(two):
    a, _ = two
    pairs = rx.swaps(store_of(a))
    conn = sqlite3.connect(store_of(a))
    run_id = conn.execute("SELECT run_id FROM run_log ORDER BY started_at LIMIT 1").fetchone()[0]
    conn.close()
    other = "f" * 32                                   # a run id no run of this store had
    text = rx.normalise(f"Run `{run_id[:8]}` and {run_id} beside {other}", pairs)
    assert run_id[:8] not in text and other in text


# -- planted controls: the comparison can fail, and says where -------------------------------


def test_a_changed_stored_value_is_named_by_table(two, tmp_path):
    a, b = two
    c = copy_of(b, tmp_path / "c")
    execute(c, "UPDATE measurement SET futeq_oi = futeq_oi || '1' WHERE (isin, trade_date) = "
               "(SELECT isin, trade_date FROM measurement ORDER BY isin, trade_date LIMIT 1)")
    assert [d.where for d in rx.compare(a, c)] == ["store: measurement"]


def test_a_changed_code_version_is_a_difference(two, tmp_path):
    a, b = two
    c = copy_of(b, tmp_path / "c")
    execute(c, "UPDATE run_log SET code_version = 'other'")
    assert [d.where for d in rx.compare(a, c)] == ["store: run_log"]


def test_a_changed_report_line_is_named_with_its_line(two, tmp_path):
    a, b = two
    c = copy_of(b, tmp_path / "c")
    page = c / "reports" / "2026-10-13.md"
    lines = page.read_text(encoding="utf-8").split("\n")
    lines[4] += " (planted)"
    page.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    found = rx.compare(a, c)
    assert [d.where for d in found] == ["report: 2026-10-13.md"]
    assert "line 5" in found[0].detail and "(planted)" in found[0].detail


def test_a_missing_report_is_a_difference(two, tmp_path):
    a, b = two
    c = copy_of(b, tmp_path / "c")
    (c / "reports" / "2026-10-14.html").unlink()
    assert [d.where for d in rx.compare(a, c)] == ["reports"]


def test_two_empty_folders_are_not_called_the_same(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    assert [d.where for d in rx.compare(tmp_path / "x", tmp_path / "y")] == ["nothing to compare"]


def test_the_planted_control_passes_when_the_check_can_fail(two, tmp_path):
    a, b = two
    assert rx.planted_control(a, b, tmp_path / "control") == []
    assert not (tmp_path / "control").exists()


def test_the_planted_control_reports_a_check_that_cannot_fail(two, tmp_path, monkeypatch):
    a, b = two
    monkeypatch.setattr(rx, "compare", lambda *_: [])
    problems = rx.planted_control(a, b, tmp_path / "control")
    assert problems and "cannot fail" in problems[0]


# -- the real-year script: what it refuses before running anything ---------------------------


def _script():
    spec = importlib.util.spec_from_file_location(
        "check_reproducible", REPO / "scripts" / "check_reproducible.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _never(*_a, **_k):
    pytest.fail("ran a replay")


def test_the_script_refuses_a_dirty_tree(tmp_path, capsys):
    code = _script().main(["--from", FIRST, "--to", LAST, "--work", str(tmp_path / "w")],
                          git_status=lambda: " M src/sentinel/engine.py", run_replay=_never)
    assert code == 2 and "dirty" in capsys.readouterr().err


def test_the_script_refuses_seeds_that_hash_alike(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rx, "hash_of_probe", lambda seed: 7)
    code = _script().main(["--from", FIRST, "--to", LAST, "--work", str(tmp_path / "w")],
                          git_status=lambda: "", run_replay=_never)
    assert code == 2 and "PYTHONHASHSEED" in capsys.readouterr().err


def test_the_script_refuses_a_work_folder_that_is_not_empty(tmp_path, capsys):
    work = tmp_path / "w"
    work.mkdir()
    (work / "old.txt").write_text("x", encoding="utf-8")
    code = _script().main(["--from", FIRST, "--to", LAST, "--work", str(work)],
                          git_status=lambda: "", run_replay=_never)
    assert code == 2 and "not empty" in capsys.readouterr().err
