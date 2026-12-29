import contextlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from benchmark import attempts as at
from benchmark import report
from benchmark.cli import main
from benchmark.evidence import import_payload
from benchmark.store import BenchmarkError, atomic_write_json
from tests.helpers import FIXTURES, FixtureCase

REPO = Path(__file__).resolve().parents[1]


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Reporting(FixtureCase):
    def test_empty_experiment(self):
        text, summary = report.render(self.root)
        self.assertIn("attempted pairs: 0", text)
        self.assertIn("N/A: fewer than two providers", text)
        self.assertNotIn(" 0.00 ", text)  # undefined rates are N/A, not zero

    def test_partial_experiment_shows_missing_provider(self):
        aid = self.register()
        self.start(aid)
        at.transition(self.root, aid, "quota_limited", "credits exhausted")
        text, _ = report.render(self.root)
        self.assertIn("| Alpha (synthetic) | quota |", text)
        self.assertIn("| beta | 01 | unattempted |", text)

    def test_complete_experiment_and_determinism(self):
        for provider, login in (("alpha", "alpha-bot[bot]"), ("beta", "beta-bot[bot]")):
            for case in ("01", "07"):
                aid = self.register(provider=provider, case=case)
                self.start(aid)
                import_payload(self.root, aid, "github", {"reviews": [
                    {"id": 1, "user": {"login": login}, "body": "SYNTHETIC done",
                     "submitted_at": "2026-12-01T10:01:00Z"}]})
                at.transition(self.root, aid, "completed", "done", evidence=["github-review-1"])
                self.write_findings(aid, [])
        first = report.write(self.root)
        a = first.read_bytes()
        b = report.write(self.root).read_bytes()
        self.assertEqual(a, b)
        text = a.decode()
        self.assertIn("shared cases: 01, 07", text)
        self.assertIn("| alpha | 0 | 0 | N/A | 0 | 1 | 0.00 |", text)  # recall 0/1 is defined: 0.00, not N/A

    def test_synthetic_records_in_real_root_are_refused(self):
        aid = self.register()
        data = json.loads((self.root / "experiment" / "manifest.json").read_text())
        data["upstream"].pop("fixture")
        atomic_write_json(self.root / "experiment" / "manifest.json", data)
        with self.assertRaisesRegex(BenchmarkError, "synthetic attempts found"):
            report.render(self.root)
        text, _ = report.render(self.root, include_synthetic=True)
        self.assertIn("SYNTHETIC DATA INCLUDED", text)
        self.assertTrue(aid)

    def test_grade_sheet_hides_provider_identity(self):
        aid = self.register()
        self.start(aid)
        import_payload(self.root, aid, "github", {"review_comments": [
            {"id": 3, "user": {"login": "alpha-bot[bot]"}, "body": "SYNTHETIC. alpha-bot thinks this skips rows.",
             "created_at": "2026-12-01T10:01:00Z", "path": "reports.py", "line": 1}]})
        self.write_findings(aid, [{"finding_id": f"{aid}#F1", "status": "final", "kind": "defect",
                                   "raw_ids": ["github-review-comment-3"], "claim_quote": "this skips rows"}])
        text, mapping = report.grade_sheet(self.root)
        self.assertNotIn("alpha", text.lower())
        self.assertEqual(list(mapping.values()), [f"{aid}#F1"])


class Cli(FixtureCase):
    def test_full_workflow_through_cli(self):
        r = str(self.root)
        self.assertEqual(run_cli("--root", r, "validate", "--no-git")[0], 0)
        self.assertEqual(run_cli("--root", r, "register", "--provider", "alpha", "--case", "01",
                                 "--synthetic")[0], 0)
        aid = "alpha.01.11111111.code-only.r1"
        code, out, _ = run_cli("--root", r, "register", "--provider", "alpha", "--case", "01", "--synthetic")
        self.assertIn("already registered", out)
        self.assertEqual(run_cli("--root", r, "transition", aid, "in_progress", "--reason", "PR opened",
                                 "--pr-url", "https://github.com/synthetic-org/run-repo/pull/1")[0], 0)
        code, out, _ = run_cli("--root", r, "import-review", aid, "--from-file",
                               str(FIXTURES / "github_pr_feedback.json"))
        self.assertIn("3 new, 1 already stored", out)
        self.assertEqual(run_cli("--root", r, "transition", aid, "completed", "--reason", "summary",
                                 "--evidence", "github-review-9001")[0], 0)
        self.assertEqual(run_cli("--root", r, "normalize", aid)[0], 0)
        self.assertEqual(run_cli("--root", r, "normalize", aid, "--check")[0], 1)  # drafts remain
        self.assertEqual(run_cli("--root", r, "report")[0], 0)
        self.assertIn("done, ungraded", (self.root / "results" / "coverage.md").read_text())
        code, out, _ = run_cli("--root", r, "status")
        self.assertIn("completed", out)

    def test_operator_errors_exit_2_with_message(self):
        code, _, err = run_cli("--root", str(self.root), "transition", "nope.01.x.code-only.r1", "failed",
                               "--reason", "x")
        self.assertEqual(code, 2)
        self.assertIn("no such attempt", err)

    def test_module_entry_point(self):
        proc = subprocess.run([sys.executable, "-m", "benchmark", "--root", str(self.root), "validate", "--no-git"],
                              cwd=REPO, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
