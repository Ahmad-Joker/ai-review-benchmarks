import json

from benchmark import attempts as at
from benchmark.evidence import import_payload
from benchmark.store import BenchmarkError, atomic_write_json
from tests.helpers import FixtureCase, MANIFEST


class Registration(FixtureCase):
    def test_register_is_idempotent(self):
        first = self.register()
        again = at.register(self.root, "alpha", "01", "code-only", "r1", synthetic=True)
        self.assertEqual(again[0]["attempt_id"], first)
        self.assertFalse(again[1])
        self.assertEqual(len(at.Store(self.root).all()), 1)

    def test_attempt_key_includes_revision(self):
        aid = self.register()
        self.assertEqual(aid, "alpha.01.11111111.code-only.r1")

    def test_second_measured_attempt_for_pair_is_refused(self):
        self.register()
        with self.assertRaisesRegex(BenchmarkError, "already the measured attempt"):
            self.register(run_id="r2")

    def test_intentional_repeat_gets_its_own_identity(self):
        first = self.register()
        repeat = self.register(run_id="r2", kind="repeat", of=first)
        self.assertNotEqual(first, repeat)
        self.assertEqual(at.Store(self.root).get(repeat)["of"], first)

    def test_repeat_requires_of(self):
        self.register()
        with self.assertRaisesRegex(BenchmarkError, "must name the attempt"):
            self.register(run_id="r2", kind="repeat")

    def test_unknown_provider_has_actionable_message(self):
        with self.assertRaisesRegex(BenchmarkError, "add it to experiment/manifest.json"):
            self.register(provider="gamma")

    def test_synthetic_attempt_refused_in_real_root(self):
        data = json.loads(json.dumps(MANIFEST))
        data["upstream"].pop("fixture")
        atomic_write_json(self.root / "experiment" / "manifest.json", data)
        with self.assertRaisesRegex(BenchmarkError, "fixture root"):
            self.register(synthetic=True)

    def test_real_attempt_refused_in_fixture_root(self):
        with self.assertRaisesRegex(BenchmarkError, "fixture root"):
            self.register(synthetic=False)


class Lifecycle(FixtureCase):
    def test_happy_path_and_history(self):
        aid = self.register()
        self.start(aid)
        import_payload(self.root, aid, "github", self.payload("github_pr_feedback.json"))
        at.transition(self.root, aid, "completed", "summary posted", evidence=["github-review-9001"])
        record = at.Store(self.root).get(aid)
        self.assertEqual([h["to"] for h in record["history"]], ["pending", "in_progress", "completed"])
        self.assertEqual(record["window"]["deadline"], "2026-12-01T11:00:00Z")

    def test_duplicate_event_is_a_no_op(self):
        aid = self.register()
        self.start(aid)
        _, changed = at.transition(self.root, aid, "in_progress", "webhook redelivered",
                                   pr_url="https://github.com/synthetic-org/run-repo/pull/1")
        self.assertFalse(changed)
        self.assertEqual(len(at.Store(self.root).get(aid)["history"]), 2)

    def test_invalid_transition(self):
        aid = self.register()
        with self.assertRaisesRegex(BenchmarkError, "cannot move from pending to completed"):
            at.transition(self.root, aid, "completed", "skip ahead", evidence=["x"])

    def test_terminal_states_are_final(self):
        aid = self.register()
        self.start(aid)
        at.transition(self.root, aid, "quota_limited", "provider said credits exhausted")
        with self.assertRaisesRegex(BenchmarkError, "terminal state"):
            at.transition(self.root, aid, "in_progress", "try again",
                          pr_url="https://github.com/synthetic-org/run-repo/pull/1")

    def test_start_requires_pr_url(self):
        aid = self.register()
        with self.assertRaisesRegex(BenchmarkError, "--pr-url"):
            at.transition(self.root, aid, "in_progress", "go")

    def test_completion_requires_existing_evidence(self):
        aid = self.register()
        self.start(aid)
        with self.assertRaisesRegex(BenchmarkError, "needs --evidence"):
            at.transition(self.root, aid, "completed", "done")
        with self.assertRaisesRegex(BenchmarkError, "unknown raw evidence"):
            at.transition(self.root, aid, "completed", "done", evidence=["github-review-404"])

    def test_completed_review_with_zero_findings(self):
        """A quiet review is completed (it has a summary item), not failed or missing."""
        aid = self.register(case="07")
        self.start(aid)
        import_payload(self.root, aid, "github", {"reviews": [
            {"id": 1, "user": {"login": "alpha-bot[bot]"}, "body": "SYNTHETIC. No issues found.",
             "submitted_at": "2026-12-01T10:03:00Z", "html_url": "https://example.invalid/r/1"}]})
        record, _ = at.transition(self.root, aid, "completed", "clean review", evidence=["github-review-1"])
        self.assertEqual(record["state"], "completed")

    def test_retry_only_after_failure(self):
        aid = self.register()
        self.start(aid)
        with self.assertRaisesRegex(BenchmarkError, "only failed or timed-out"):
            self.register(run_id="r2", kind="retry", of=aid)
        at.transition(self.root, aid, "failed", "provider error 500")
        retry = self.register(run_id="r2", kind="retry", of=aid)
        self.assertEqual(at.Store(self.root).get(retry)["kind"], "retry")

    def test_interrupted_write_leaves_readable_state(self):
        aid = self.register()
        # Simulate a crash mid-write: a temp file exists beside the real record.
        stray = at.attempts_dir(self.root) / f".{aid}.json.123.tmp"
        stray.write_text('{"attempt_id": "half', encoding="utf-8")
        self.assertEqual([r["attempt_id"] for r in at.Store(self.root).all()], [aid])
        self.start(aid)  # resumes normally
        self.assertEqual(at.Store(self.root).get(aid)["state"], "in_progress")


class ReviewFixes(FixtureCase):
    """Regression tests for issues found in the first self-review pass (docs/ENGINEERING_REVIEW.md)."""

    def test_late_item_cannot_complete_an_attempt(self):
        aid = self.register()
        self.start(aid)
        import_payload(self.root, aid, "github", {"reviews": [
            {"id": 5, "user": {"login": "alpha-bot[bot]"}, "body": "SYNTHETIC late summary",
             "submitted_at": "2026-12-01T13:00:00Z"}]})
        with self.assertRaisesRegex(BenchmarkError, "timed_out"):
            at.transition(self.root, aid, "completed", "done", evidence=["github-review-5"])
        at.transition(self.root, aid, "timed_out", "no on-time review")

    def test_window_can_start_at_recorded_pr_time(self):
        aid = self.register()
        at.transition(self.root, aid, "in_progress", "PR opened earlier",
                      pr_url="https://github.com/synthetic-org/run-repo/pull/1", started_at="2026-12-01T09:30:00Z")
        record = at.Store(self.root).get(aid)
        self.assertEqual(record["window"]["deadline"], "2026-12-01T10:30:00Z")
        self.set_now("2026-12-01T10:31:00Z")
        self.assertTrue(at.window_closed(record))

    def test_future_start_time_rejected(self):
        aid = self.register()
        with self.assertRaisesRegex(BenchmarkError, "future"):
            at.transition(self.root, aid, "in_progress", "x", pr_url="https://github.com/o/r/pull/1",
                          started_at="2026-12-02T00:00:00Z")

    def test_concurrent_command_is_refused_while_lock_held(self):
        aid = self.register()
        at.lock_path(self.root, aid).write_text("999", encoding="utf-8")
        with self.assertRaisesRegex(BenchmarkError, "another command holds"):
            self.start(aid)
        at.lock_path(self.root, aid).unlink()
        self.start(aid)

    def test_attempt_on_superseded_revision_is_listed_not_dropped(self):
        from benchmark import scoring as sc
        aid = self.register()
        data = json.loads(json.dumps(MANIFEST))
        data["cases"][0]["head_sha"] = "9" * 40
        atomic_write_json(self.root / "experiment" / "manifest.json", data)
        result = sc.build_matrix(self.root)
        self.assertEqual(result["superseded"], [aid])
        self.assertEqual(result["cells"][("alpha", "01", "code-only")].status, "unattempted")
