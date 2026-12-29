from benchmark import attempts as at
from benchmark import findings as fd
from benchmark import scoring as sc
from benchmark.evidence import import_payload
from tests.helpers import FixtureCase

QUOTE = "Using scheduled_at as the cursor skips rows that share the same timestamp"


def finding(aid, n, quote=QUOTE, raw="github-review-comment-7001", status="final"):
    return {"finding_id": f"{aid}#F{n}", "status": status, "kind": "defect", "raw_ids": [raw],
            "claim_quote": quote, "location": {"path": "reports.py", "line": 45}}


def grade(judgment, match=None, dup=None):
    return {"judgment": judgment, "matches_expected": match, "duplicate_of": dup, "reasoning": "synthetic"}


class Base(FixtureCase):
    def completed(self, provider="alpha", case="01", **kw):
        aid = self.register(provider=provider, case=case, **kw)
        self.start(aid)
        import_payload(self.root, aid, "github", self.payload("github_pr_feedback.json")
                       if provider == "alpha" else _beta_payload())
        first = "github-review-9001" if provider == "alpha" else "github-review-1"
        at.transition(self.root, aid, "completed", "done", evidence=[first])
        return aid

    def cell(self, provider="alpha", case="01"):
        return sc.build_matrix(self.root)["cells"][(provider, case, "code-only")]


def _beta_payload():
    return {"reviews": [{"id": 1, "user": {"login": "beta-bot[bot]"}, "body": "SYNTHETIC. Looks fine.",
                         "submitted_at": "2026-12-01T10:02:00Z"}]}


class Normalization(Base):
    def test_quote_must_be_verbatim(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1, quote="The cursor is wrong")])
        self.assertTrue(any("not verbatim" in p for p in fd.check(self.root, aid)))

    def test_whitespace_differences_allowed(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1, quote="Using  scheduled_at\nas the cursor")])
        self.assertEqual(fd.check(self.root, aid), [])

    def test_drafts_block_scoring(self):
        aid = self.completed()
        fd.draft(self.root, aid)
        self.assertEqual(self.cell().status, "completed (grading pending)")

    def test_quote_from_another_attempt_rejected(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1, raw="github-review-comment-999")])
        self.assertTrue(any("unknown raw ids" in p for p in fd.check(self.root, aid)))


class Counting(Base):
    def test_all_judgments_counted(self):
        aid = self.completed()
        fs = [finding(aid, n) for n in range(1, 6)]
        self.write_findings(aid, fs, non_claims=2)
        self.write_grades({
            f"{aid}#F1": grade("confirmed", "E01"),
            f"{aid}#F2": grade("duplicate", dup=f"{aid}#F1"),
            f"{aid}#F3": grade("false_positive"),
            f"{aid}#F4": grade("context_dependent"),
            f"{aid}#F5": grade("unverified"),
        })
        c = self.cell().counts
        self.assertEqual((c["confirmed"], c["duplicate"], c["false_positive"], c["context_dependent"],
                          c["unverified"], c["non_claims"]), (1, 1, 1, 1, 1, 2))
        self.assertEqual((c["detected"], c["missed"], c["unexpected_confirmed"]), (1, 0, 0))
        t = sc.totals([self.cell()])
        self.assertEqual(t["precision"], 0.5)
        self.assertEqual(t["excluded_from_precision"], 3)

    def test_unexpected_confirmed_finding(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1)])
        self.write_grades({f"{aid}#F1": grade("confirmed")})
        c = self.cell().counts
        self.assertEqual((c["unexpected_confirmed"], c["detected"], c["missed"]), (1, 0, 1))

    def test_false_positive_cannot_match_expected(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1)])
        self.write_grades({f"{aid}#F1": grade("false_positive", "E01")})
        cell = self.cell()
        self.assertFalse(cell.graded)
        self.assertTrue(any("only confirmed or context_dependent" in p for p in cell.problems))

    def test_duplicate_must_point_inside_attempt(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1)])
        self.write_grades({f"{aid}#F1": grade("duplicate", dup="other#F9")})
        self.assertFalse(self.cell().graded)

    def test_ungraded_finding_leaves_cell_pending(self):
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1)])
        self.assertEqual(self.cell().status, "completed (grading pending)")

    def test_unverified_expected_issue_not_eligible(self):
        aid = self.completed(case="02")
        self.write_findings(aid, [])
        cell = self.cell(case="02")
        self.assertEqual(cell.eligible_ids, ["E02"])  # E02b is unverified
        self.assertEqual(cell.missed_ids, ["E02"])

    def test_zero_findings_on_correct_case_gives_na_rates(self):
        aid = self.completed(case="07")
        self.write_findings(aid, [])
        t = sc.totals([self.cell(case="07")])
        self.assertEqual((t["graded_reviews"], t["precision"], t["recall"]), (1, None, None))


class Exclusions(Base):
    def test_failed_attempt_contributes_no_miss(self):
        aid = self.register()
        self.start(aid)
        at.transition(self.root, aid, "failed", "provider 500")
        cell = self.cell()
        self.assertEqual(cell.status, "failed")
        self.assertIsNone(cell.counts)
        self.assertEqual(sc.totals([cell])["missed"], 0)
        self.assertIsNone(sc.totals([cell])["recall"])

    def test_quota_limited_attempt_contributes_no_miss(self):
        aid = self.register()
        self.start(aid)
        at.transition(self.root, aid, "quota_limited", "credits exhausted")
        self.assertIsNone(self.cell().counts)

    def test_unattempted_cells_reported(self):
        self.assertEqual(self.cell(provider="beta").status, "unattempted")

    def test_retry_chain_scores_completed_retry(self):
        aid = self.register()
        self.start(aid)
        at.transition(self.root, aid, "failed", "provider 500")
        retry = self.register(run_id="r2", kind="retry", of=aid)
        self.start(retry, number=2)
        import_payload(self.root, retry, "github", self.payload("github_pr_feedback.json"))
        at.transition(self.root, retry, "completed", "done", evidence=["github-review-9001"])
        self.write_findings(retry, [])
        cell = self.cell()
        self.assertEqual((cell.attempt_id, cell.retries, cell.status), (retry, 1, "completed"))

    def test_repeat_is_reported_separately(self):
        aid = self.completed()
        self.write_findings(aid, [])
        repeat = self.register(run_id="r2", kind="repeat", of=aid)
        data = sc.build_matrix(self.root)
        self.assertEqual(data["cells"][("alpha", "01", "code-only")].attempt_id, aid)
        self.assertEqual([r.attempt_id for r in data["repeats"]], [repeat])

    def test_late_only_findings_excluded(self):
        aid = self.completed()
        import_payload(self.root, aid, "github", {"issue_comments": [
            {"id": 77, "user": {"login": "alpha-bot[bot]"}, "body": "SYNTHETIC late claim",
             "created_at": "2026-12-01T12:00:00Z"}]})
        self.write_findings(aid, [finding(aid, 1, quote="late claim", raw="github-issue-comment-77")])
        self.assertEqual(self.cell().counts["confirmed"] + self.cell().counts["false_positive"], 0)


class SharedCases(Base):
    def test_comparison_uses_only_common_completed_cases(self):
        a1 = self.completed("alpha", "01")
        a2 = self.completed("alpha", "02")
        b1 = self.completed("beta", "01")
        for aid in (a1, a2, b1):
            self.write_findings(aid, [])
        cells = sc.build_matrix(self.root)["cells"]
        self.assertEqual(sc.shared_cases(cells, ["alpha", "beta"], "code-only"), ["01"])

    def test_blind_labels_resolve_to_finding_ids(self):
        from benchmark import report
        aid = self.completed()
        self.write_findings(aid, [finding(aid, 1)])
        report.write_grade_sheet(self.root)
        label = report.blind_label(f"{aid}#F1")
        self.write_grades({label: grade("confirmed", "E01")})
        self.assertEqual(self.cell().counts["detected"], 1)
