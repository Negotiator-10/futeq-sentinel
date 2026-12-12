"""One replay of the given paths in a process of its own, for tests/test_reproduce.py (#035
item 14). The test builds the synthetic data once and hands both processes the same paths, so
their inputs, and so their input checksums, are the same files.

    python -m tests.replay_child PATHS_JSON FROM TO OUT

After the replay it writes hash("sentinel") to OUT/hash.txt, so the test can see that the two
processes really hashed strings differently. compare() reads only OUT/store and OUT/reports.

Written by Claude, for the reproducibility check in #035.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from sentinel import replay, runner


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    base = runner.RunPaths(**{k: None if v is None else Path(v) for k, v in spec.items()})
    out = Path(argv[4])
    result = replay.replay(dt.date.fromisoformat(argv[2]), dt.date.fromisoformat(argv[3]),
                           base, out, log=lambda *_: None)
    (out / "hash.txt").write_text(str(hash("sentinel")), encoding="utf-8")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
