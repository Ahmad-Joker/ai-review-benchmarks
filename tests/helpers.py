"""Synthetic test fixtures. NOTHING HERE IS A REAL REVIEW.

Every fixture root is created in a temporary directory with ``"fixture": true`` in its
manifest. The harness refuses to register synthetic attempts anywhere else and refuses to
report synthetic attempts found in a real root.
"""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from benchmark import attempts as at
from benchmark.store import atomic_write_json

FIXTURES = Path(__file__).with_name("fixtures")
BASE = "a" * 40
HEADS = {"01": "1" * 40, "02": "2" * 40, "07": "7" * 40}

MANIFEST = {
    "schema": 1,
    "upstream": {"fixture": True, "url": "synthetic", "commit": "f" * 40, "base_ref": "pilot/base",
                 "base_sha": BASE},
    "review_window_minutes": 60,
    "conditions": {"code-only": {"description": "synthetic", "requires_snapshot": False},
                   "snapshot": {"description": "synthetic", "requires_snapshot": True}},
    "providers": {"alpha": {"display": "Alpha (synthetic)", "github_logins": ["alpha-bot[bot]"]},
                  "beta": {"display": "Beta (synthetic)", "github_logins": ["beta-bot[bot]"]}},
    "cases": [
        {"id": cid, "origin": "official", "source": f"cases/{cid}", "title_sha256": "x", "body_sha256": "x",
         "base_ref": "pilot/base", "base_sha": BASE, "head_ref": f"pilot/{cid}", "head_sha": sha,
         "changed_files": ["reports.py"], "diff_sha256": "x", "conditions": ["code-only"]}
        for cid, sha in HEADS.items()
    ],
}

EXPECTED = {"schema": 1, "cases": {
    "01": {"issues": [{"id": "E01", "verified": True, "conditions": ["code-only"]}]},
    "02": {"issues": [{"id": "E02", "verified": True, "conditions": ["code-only"]},
                      {"id": "E02b", "verified": False, "conditions": ["code-only"]}]},
    "07": {"issues": []},
}}


def manifest_copy():
    return copy.deepcopy(MANIFEST)


class FixtureCase(unittest.TestCase):
    """Gives each test a fresh synthetic experiment root and a fixed clock."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        atomic_write_json(self.root / "experiment" / "manifest.json", MANIFEST)
        atomic_write_json(self.root / "private" / "expected.json", EXPECTED)
        self._old_now = os.environ.get("BENCH_NOW")
        self.set_now("2026-12-01T10:00:00Z")

    def tearDown(self):
        if self._old_now is None:
            os.environ.pop("BENCH_NOW", None)
        else:
            os.environ["BENCH_NOW"] = self._old_now
        self._tmp.cleanup()

    def set_now(self, value):
        os.environ["BENCH_NOW"] = value

    # -- shortcuts -------------------------------------------------------------------------
    def register(self, provider="alpha", case="01", **kw):
        kw.setdefault("synthetic", True)
        return at.register(self.root, provider, case, kw.pop("condition", "code-only"),
                           kw.pop("run_id", "r1"), **kw)[0]["attempt_id"]

    def start(self, aid, number=1):
        at.transition(self.root, aid, "in_progress", "PR opened",
                      pr_url=f"https://github.com/synthetic-org/run-repo/pull/{number}")

    def payload(self, name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def write_findings(self, aid, findings, non_claims=0):
        atomic_write_json(self.root / "experiment" / "findings" / f"{aid}.json",
                          {"attempt_id": aid, "findings": findings, "non_claims": non_claims})

    def write_grades(self, grades):
        atomic_write_json(self.root / "private" / "grades.json", {"grades": grades})
