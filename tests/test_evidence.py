import copy

from benchmark import evidence as ev
from benchmark.store import BenchmarkError
from tests.helpers import FixtureCase


class Import(FixtureCase):
    def setUp(self):
        super().setUp()
        self.aid = self.register()
        self.start(self.aid)
        self.fixture = self.payload("github_pr_feedback.json")

    def raw_files(self):
        return sorted(p.name for p in ev.raw_dir(self.root, self.aid).glob("*.json"))

    def test_import_filters_by_bot_login_and_dedupes_within_payload(self):
        s = ev.import_payload(self.root, self.aid, "github", self.fixture)
        # 1 review + 1 inline comment (delivered twice) + 1 issue comment; human review ignored.
        self.assertEqual((s["new"], s["duplicate"]), (3, 1))
        ids = ev.raw_ids(self.root, self.aid)
        self.assertEqual(ids, {"github-review-9001", "github-review-comment-7001", "github-issue-comment-5001"})

    def test_reimport_is_idempotent(self):
        ev.import_payload(self.root, self.aid, "github", self.fixture)
        before = self.raw_files()
        s = ev.import_payload(self.root, self.aid, "github", self.fixture)
        self.assertEqual(s["new"], 0)
        self.assertEqual(self.raw_files(), before)  # payload not saved twice either

    def test_original_text_and_provenance_preserved(self):
        ev.import_payload(self.root, self.aid, "github", self.fixture)
        items = {i["raw_id"]: i for i in ev.load_items(self.root, self.aid)}
        c = items["github-review-comment-7001"]
        original = self.fixture["review_comments"][0]
        self.assertEqual(c["body"], original["body"])
        self.assertEqual((c["path"], c["line"], c["url"], c["github_id"]), ("reports.py", 45, original["html_url"], 7001))
        self.assertEqual(c["case_revision"], "1" * 40)
        self.assertEqual(c["collected_at"], "2026-12-01T10:00:00Z")

    def test_missing_url_and_timestamp_recorded_as_unavailable(self):
        ev.import_payload(self.root, self.aid, "github", self.fixture)
        item = [i for i in ev.load_items(self.root, self.aid) if i["raw_id"] == "github-issue-comment-5001"][0]
        self.assertIn("url", item["unavailable"])
        self.assertIn("created_at", item["unavailable"])
        self.assertFalse(item["late"])  # unknown time is not treated as late

    def test_edited_comment_is_a_new_version_and_first_response_kept(self):
        ev.import_payload(self.root, self.aid, "github", self.fixture)
        edited = copy.deepcopy(self.fixture)
        edited["review_comments"][0]["body"] += " (edited)"
        s = ev.import_payload(self.root, self.aid, "github", edited)
        self.assertEqual(s["edited"], 1)
        first = {i["raw_id"]: i for i in ev.first_response_items(self.root, self.aid)}
        self.assertNotIn("(edited)", first["github-review-comment-7001"]["body"])
        self.assertIn("github-review-comment-7001.v2", ev.raw_ids(self.root, self.aid))

    def test_items_after_window_are_late(self):
        late = {"issue_comments": [{"id": 1, "user": {"login": "alpha-bot[bot]"}, "body": "SYNTHETIC late",
                                    "created_at": "2026-12-01T11:30:00Z"}]}
        ev.import_payload(self.root, self.aid, "github", late)
        self.assertEqual(ev.first_response_items(self.root, self.aid), [])

    def test_malformed_payloads_rejected(self):
        with self.assertRaisesRegex(BenchmarkError, "unexpected GitHub payload sections"):
            ev.import_payload(self.root, self.aid, "github", {"pulls": []})
        with self.assertRaisesRegex(BenchmarkError, "no id"):
            ev.import_payload(self.root, self.aid, "github", {"reviews": [{"body": "x"}]})
        with self.assertRaisesRegex(BenchmarkError, "id, author and body"):
            ev.import_payload(self.root, self.aid, "manual", [{"body": "x"}])

    def test_import_before_start_refused(self):
        other = self.register(case="02")
        with self.assertRaisesRegex(BenchmarkError, "start it"):
            ev.import_payload(self.root, other, "github", self.fixture)

    def test_resume_after_interrupted_import(self):
        ev.import_payload(self.root, self.aid, "github", self.fixture)
        directory = ev.raw_dir(self.root, self.aid)
        (directory / "github-issue-comment-5001.json").unlink()  # item never got written
        (directory / ".github-issue-comment-5001.json.9.tmp").write_text("{", encoding="utf-8")
        s = ev.import_payload(self.root, self.aid, "github", self.fixture)
        self.assertEqual(s["new"], 1)
        self.assertEqual(len(ev.load_items(self.root, self.aid)), 3)

    def test_manual_adapter_keeps_provenance_note(self):
        ev.import_payload(self.root, self.aid, "manual", [
            {"id": "m1", "author": "alpha dashboard", "body": "SYNTHETIC manual export",
             "provenance_note": "copied from the provider web UI"}])
        item = [i for i in ev.load_items(self.root, self.aid) if i["source"] == "manual"][0]
        self.assertEqual(item["provenance_note"], "copied from the provider web UI")
        self.assertIn("url", item["unavailable"])

    def test_raw_evidence_never_overwritten(self):
        from benchmark.store import write_once_json
        path = self.root / "x.json"
        self.assertTrue(write_once_json(path, {"a": 1}))
        self.assertFalse(write_once_json(path, {"a": 1}))
        with self.assertRaises(BenchmarkError):
            write_once_json(path, {"a": 2})
