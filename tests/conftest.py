"""Shared fixtures.

`nse_built` builds the real-data fixtures from NSE's files in `data/` into a temporary directory,
once per session, and checks every file against `tests/fixtures/nse_built.sha256`. NSE's content
is never committed (`DECISIONS.md` #010 addendum), so:

* with none of the NSE files in `data/` - CI, or a fresh clone - the tests that need them skip;
* with some but not all, they fail: a half-downloaded `data/` is a mistake to be told about;
* with all of them, a build that differs from a recorded hash fails rather than being used.

`expect` gives the real-data tests their per-stock values from `data/local_expected.json`, which is
gitignored like the files it describes, so no real symbol sits next to a figure in the repository
(`DECISIONS.md` #037 item 5). The file is checked against `tests/fixtures/local_expected.sha256`;
without the file, or without a key, the test skips and names what is missing.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import socket
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LOCAL_EXPECTED = REPO / "data" / "local_expected.json"
LOCAL_EXPECTED_HASH = REPO / "tests" / "fixtures" / "local_expected.sha256"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_nse_fixtures", REPO / "scripts" / "build_nse_fixtures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def network_attempts(monkeypatch):
    """No test reaches the network (#033 item 12). Every socket connection is refused, and each
    attempt is recorded, so a test whose code swallows the error still fails here. A test that
    makes an attempt on purpose clears the list."""
    attempts: list = []

    def refuse(self, address, *args, **kwargs):
        attempts.append(address)
        raise OSError(f"network blocked in tests: {address!r}")

    def refuse_lookup(host, *args, **kwargs):
        attempts.append(host)
        raise OSError(f"network blocked in tests: lookup of {host!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse_lookup)
    yield attempts
    assert not attempts, f"a test tried to reach the network: {attempts}"


@pytest.fixture(scope="session")
def nse_built(tmp_path_factory) -> Path:
    b = _builder()
    present = [n for n in b.required_files() if (b.DATA / n).is_file()]
    if not present:
        pytest.skip("needs NSE's files in data/, which are downloaded by hand and never "
                    "committed (DECISIONS.md #010 addendum)")
    out = b.build_all(tmp_path_factory.mktemp("nse_built"))
    got, want = b.built_hashes(out), b.recorded_hashes()
    bad = sorted(n for n in set(got) | set(want) if got.get(n) != want.get(n))
    assert not bad, f"built fixtures differ from tests/fixtures/nse_built.sha256: {bad}"
    return out


@pytest.fixture(scope="session")
def local_expected() -> dict:
    if not LOCAL_EXPECTED.is_file():
        pytest.skip("needs data/local_expected.json, the real-data tests' per-stock values, kept "
                    "out of git (DECISIONS.md #037 item 5)")
    raw = LOCAL_EXPECTED.read_bytes()
    want = LOCAL_EXPECTED_HASH.read_text(encoding="utf-8").split()[0]
    got = hashlib.sha256(raw).hexdigest()
    assert got == want, (f"data/local_expected.json differs from tests/fixtures/"
                         f"local_expected.sha256: {got} != {want}")
    return json.loads(raw)


@pytest.fixture
def expect(local_expected):
    """`expect(key)`: the recorded value, or a skip naming the key when it is not recorded."""
    def get(key: str):
        if key not in local_expected:
            pytest.skip(f"data/local_expected.json has no {key!r}")
        return local_expected[key]
    return get
