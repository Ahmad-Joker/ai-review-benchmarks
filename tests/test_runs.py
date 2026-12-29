import json
import shutil
import tempfile
import unittest
from pathlib import Path

from benchmark import manifest as mf
from benchmark import runs
from benchmark.store import BenchmarkError

REPO = Path(__file__).resolve().parents[1]
PLAN = {"base_sha": "a" * 40, "cases": [{"branch": "page-history", "head_sha": "1" * 40}]}


def payload(private=True, extra_file=None, sha="1" * 40):
    branches = [{"name": "main", "commit": {"sha": "a" * 40}}, {"name": "page-history", "commit": {"sha": sha}}]
    files = ["README.md", "console.py", "reports.py", "migrations/001_initial.sql"] + ([extra_file] if extra_file else [])
    tree = {"tree": [{"path": f, "type": "blob"} for f in files], "truncated": False}
    return {"private": private}, branches, {"main": tree, "page-history": tree}


class RemoteIsolation(unittest.TestCase):
    def test_clean_repository(self):
        self.assertEqual(runs.check_remote_payload(*payload(), PLAN), [])

    def test_public_repository_flagged(self):
        self.assertIn("repository is not private", runs.check_remote_payload(*payload(private=False), PLAN))

    def test_answer_key_file_flagged(self):
        problems = runs.check_remote_payload(*payload(extra_file="private/expected.json"), PLAN)
        self.assertTrue(any("private/expected.json" in p for p in problems))

    def test_case_catalog_flagged(self):
        problems = runs.check_remote_payload(*payload(extra_file="cases/01/change.patch"), PLAN)
        self.assertTrue(problems)

    def test_wrong_head_commit_flagged(self):
        problems = runs.check_remote_payload(*payload(sha="2" * 40), PLAN)
        self.assertTrue(any("page-history is 222222222222" in p for p in problems))


class PrInputs(unittest.TestCase):
    def test_snapshot_body_appends_evidence_verbatim(self):
        m = mf.load(REPO)
        _, code_body = runs.pr_inputs(REPO, m.case("05"), "code-only")
        _, snap_body = runs.pr_inputs(REPO, m.case("05"), "snapshot")
        self.assertTrue(snap_body.startswith(code_body.rstrip("\n")))
        self.assertIn('"max_rows_per_request": 40', snap_body)
        self.assertNotIn("Deployment snapshot", code_body)

    def test_branch_names_do_not_reveal_the_benchmark(self):
        p = runs.plan(REPO, "proofline", "code-only", "scheduled-reports-1")
        for c in p["cases"]:
            self.assertNotRegex(c["branch"], r"pilot|case|bench|held")


@unittest.skipUnless((REPO / ".git").exists() and shutil.which("git"), "needs the git checkout")
class Prepare(unittest.TestCase):
    def test_prepared_repository_contains_only_app_files_and_pinned_commits(self):
        try:
            mf.git(REPO, "cat-file", "-e", mf.load(REPO).upstream["base_sha"] + "^{commit}")
        except BenchmarkError:
            self.skipTest("upstream refs not fetched")
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = runs.prepare(REPO, "greptile", "code-only", "scheduled-reports-x", Path(tmp))
            p = json.loads(plan_path.read_text(encoding="utf-8"))
            self.assertEqual(len(p["cases"]), 9)
            self.assertEqual(runs.check_local(Path(tmp) / "scheduled-reports-x", p), [])
            self.assertTrue(all("--private" in c or "gh repo" not in c for c in p["commands_requiring_authorization"]))


if __name__ == "__main__":
    unittest.main()
