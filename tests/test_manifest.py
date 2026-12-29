import json
import unittest
from pathlib import Path

from benchmark import manifest as mf
from benchmark.store import BenchmarkError
from tests.helpers import manifest_copy

REPO = Path(__file__).resolve().parents[1]


class StructuralValidation(unittest.TestCase):
    def parse(self, data):
        return mf.parse(data, Path("."))

    def assertRejected(self, data, fragment):
        with self.assertRaises(BenchmarkError) as ctx:
            self.parse(data)
        self.assertIn(fragment, str(ctx.exception))

    def test_valid_fixture_parses(self):
        m = self.parse(manifest_copy())
        self.assertEqual(sorted(m.cases), ["01", "02", "07"])
        self.assertEqual(m.case("01").revision, "1" * 40)

    def test_missing_base_sha(self):
        data = manifest_copy()
        del data["cases"][0]["base_sha"]
        self.assertRejected(data, "missing required field 'base_sha'")

    def test_missing_head_sha(self):
        data = manifest_copy()
        data["cases"][1]["head_sha"] = ""
        self.assertRejected(data, "missing required field 'head_sha'")

    def test_abbreviated_sha_rejected(self):
        data = manifest_copy()
        data["cases"][0]["head_sha"] = "1234567"
        self.assertRejected(data, "full 40-character commit SHA")

    def test_duplicate_case_ids(self):
        data = manifest_copy()
        data["cases"].append(dict(data["cases"][0]))
        self.assertRejected(data, "duplicate case id '01'")

    def test_unknown_condition(self):
        data = manifest_copy()
        data["cases"][0]["conditions"] = ["live-prod"]
        self.assertRejected(data, "unknown condition 'live-prod'")

    def test_snapshot_condition_requires_snapshot(self):
        data = manifest_copy()
        data["cases"][0]["conditions"] = ["code-only", "snapshot"]
        self.assertRejected(data, "requires a snapshot")

    def test_cases_must_share_one_baseline(self):
        data = manifest_copy()
        data["cases"][0]["base_sha"] = "b" * 40
        self.assertRejected(data, "share one baseline")

    def test_base_equals_head_rejected(self):
        data = manifest_copy()
        data["cases"][0]["head_sha"] = data["cases"][0]["base_sha"]
        self.assertRejected(data, "identical")

    def test_condition_mismatch_for_case(self):
        m = self.parse(manifest_copy())
        with self.assertRaises(BenchmarkError):
            m.check_condition(m.case("01"), "snapshot")


@unittest.skipUnless((REPO / ".git").exists(), "needs the git checkout")
class GitPins(unittest.TestCase):
    """Integration: the real manifest's pins must match the repository objects."""

    def setUp(self):
        self.manifest = mf.load(REPO)
        try:
            mf.git(REPO, "cat-file", "-e", f"{self.manifest.upstream['base_sha']}^{{commit}}")
        except BenchmarkError:
            self.skipTest("upstream pilot refs not fetched")

    def test_real_manifest_pins_are_valid(self):
        self.assertEqual(mf.verify_against_git(self.manifest), [])

    def test_tampered_diff_fingerprint_is_detected(self):
        data = json.loads(mf.manifest_path(REPO).read_text(encoding="utf-8"))
        data["cases"][0]["diff_sha256"] = "0" * 64
        problems = mf.verify_against_git(mf.parse(data, REPO))
        self.assertTrue(any("diff fingerprint changed" in p for p in problems), problems)

    def test_wrong_parent_is_detected(self):
        data = json.loads(mf.manifest_path(REPO).read_text(encoding="utf-8"))
        data["cases"][0]["head_sha"] = data["cases"][1]["head_sha"]  # still a real commit, wrong case
        problems = mf.verify_against_git(mf.parse(data, REPO))
        self.assertTrue(problems)


class Freeze(unittest.TestCase):
    def test_changed_frozen_file_is_reported(self):
        import tempfile
        from benchmark.store import atomic_write_json, sha256_text
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private").mkdir()
            (root / "private" / "RUBRIC.md").write_text("v1\n", encoding="utf-8")
            atomic_write_json(root / "experiment" / "freeze.json",
                              {"files": {"private/RUBRIC.md": sha256_text("v1\n")}})
            self.assertEqual(mf.check_freeze(root), [])
            (root / "private" / "RUBRIC.md").write_text("v2\n", encoding="utf-8")
            self.assertIn("changed after the freeze", mf.check_freeze(root)[0])

    def test_provider_settings_are_not_frozen_but_cases_are(self):
        import tempfile
        from benchmark.store import atomic_write_json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = manifest_copy()
            atomic_write_json(root / mf.FROZEN_MANIFEST, data)
            atomic_write_json(root / "experiment" / "freeze.json",
                              {"files": {mf.FROZEN_MANIFEST: mf.frozen_digest(root, mf.FROZEN_MANIFEST)}})
            data["providers"]["alpha"]["github_logins"].append("alpha-v2[bot]")
            atomic_write_json(root / mf.FROZEN_MANIFEST, data)
            self.assertEqual(mf.check_freeze(root), [])
            data["cases"][0]["head_sha"] = "9" * 40
            atomic_write_json(root / mf.FROZEN_MANIFEST, data)
            self.assertTrue(mf.check_freeze(root))

    def test_withheld_frozen_file_absent_is_not_a_violation(self):
        import tempfile
        from benchmark.store import atomic_write_json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atomic_write_json(root / "experiment" / "freeze.json", {"files": {"private/RUBRIC.md": "abc"}})
            self.assertIn("frozen file missing", mf.check_freeze(root)[0])
            atomic_write_json(root / "experiment" / "withheld.json", {"files": {"private/RUBRIC.md": "abc"}})
            self.assertEqual(mf.check_freeze(root), [])
            atomic_write_json(root / "experiment" / "withheld.json", {"files": {"private/RUBRIC.md": "other"}})
            self.assertTrue(mf.check_freeze(root))  # commitment must match the frozen hash

    def test_invalid_review_window_rejected(self):
        data = manifest_copy()
        data["review_window_minutes"] = 0
        with self.assertRaises(BenchmarkError):
            mf.parse(data, Path("."))


if __name__ == "__main__":
    unittest.main()
