"""Tests for the ingest API's dbt retry / quarantine logic (no Snowflake, no dbt).

Run from the repo root:  python -m pytest pipeline/tests -q
The Snowflake and dbt calls are replaced by fakes, so these tests are fast and free.
"""
import threading
import time
from pathlib import Path

import pytest

from pipeline.ingest import app as ingest


class Fakes:
    """Records calls; builds succeed or fail according to a script."""

    def __init__(self, build_results):
        self.build_results = list(build_results)  # True = pass, False = fail
        self.calls = []

    def run_dbt_build(self):
        self.calls.append("build")
        ok = self.build_results.pop(0) if self.build_results else True
        if not ok:
            raise RuntimeError("dbt build failed: fake")
        return "Done. PASS=39 ERROR=0"

    def remove_session_from_bronze(self, session_id):
        self.calls.append(f"remove:{session_id}")
        return f"Removed {session_id}: 44 raw lines"

    def load_into_snowflake(self, session_id, out_dir, files):
        self.calls.append(f"load:{session_id}")
        return f"Loaded {session_id}: 43 raw lines"


@pytest.fixture
def fakes(monkeypatch):
    def install(build_results):
        f = Fakes(build_results)
        monkeypatch.setattr(ingest, "run_dbt_build", f.run_dbt_build)
        monkeypatch.setattr(ingest, "remove_session_from_bronze", f.remove_session_from_bronze)
        monkeypatch.setattr(ingest, "load_into_snowflake", f.load_into_snowflake)
        return f
    return install


def test_build_passes_first_time(fakes):
    f = fakes([True])
    result = ingest.build_with_quarantine("s1", Path("."), [])
    assert "PASS=39" in result
    assert f.calls == ["build"]


def test_transient_failure_keeps_session(fakes):
    # first build fails (e.g. dropped connection), retry passes: nothing is removed
    f = fakes([False, True])
    result = ingest.build_with_quarantine("s1", Path("."), [])
    assert "passed on retry" in result
    assert f.calls == ["build", "build"]


def test_bad_session_is_quarantined(fakes):
    # fails twice with the session, passes without it: session stays removed
    f = fakes([False, False, True])
    with pytest.raises(RuntimeError, match="quarantined"):
        ingest.build_with_quarantine("bad", Path("."), [])
    assert f.calls == ["build", "build", "remove:bad", "build"]


def test_not_this_session_is_loaded_back(fakes):
    # fails with and without the session: the problem is elsewhere, so it is restored
    f = fakes([False, False, False])
    with pytest.raises(RuntimeError, match="loaded back into Bronze"):
        ingest.build_with_quarantine("good", Path("."), [])
    assert f.calls == ["build", "build", "remove:good", "build", "load:good"]


def test_two_ingests_never_overlap(monkeypatch):
    # load + build of two sessions must run one after the other (PIPELINE_LOCK)
    active, overlap = [0], [False]
    guard = threading.Lock()

    def step(*_args, **_kwargs):
        with guard:
            active[0] += 1
            if active[0] > 1:
                overlap[0] = True
        time.sleep(0.05)
        with guard:
            active[0] -= 1
        return "ok"

    monkeypatch.setattr(ingest, "load_into_snowflake", step)
    monkeypatch.setattr(ingest, "build_with_quarantine", step)

    threads = [threading.Thread(target=ingest.load_and_build, args=(sid, Path("."), []))
               for sid in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not overlap[0]
