# Requirements traceability

Sources: **R** = upstream `README.md` · **E** = `docs/experiment.md` · **C** = `cases/README.md` ·
**A** = `docs/aws.md` + `docs/github-aws.md` · **J** = careers page
https://proofline.sh/careers/software-engineering-intern/ (read 2026-12-05).

Status values: Verified, Implemented (verified locally), Pending authorization, Not started.

| # | Requirement | Source | Interpretation | Implementation | Verification | Status |
|---|---|---|---|---|---|---|
| 1 | Make a private working copy from the template | R step 1 | "Use this template → Private" in the candidate's account or org | Local clone on branch `benchmark`; push target not created | — | Pending authorization |
| 2 | Run the report service once; decide how to establish a change's effect | R step 1 | Run the documented commands; design behavioral checks per case | `scripts/baseline.py`, `benchmark verify-cases` | `evidence/baseline/`, `evidence/verification/` | Verified |
| 3 | Set the protocol (common batch, window, scoring) before the first run | R step 2, E | Freeze before any reviewer output exists | `PROTOCOL.md`, `private/RUBRIC.md`, `experiment/freeze.json` | `validate` checks freeze hashes; test `Freeze` | Verified |
| 4 | Keep each provider's review repo separate from harness, results, graders' notes | R step 2, E | One private run repo per provider/condition built from pinned commits only | `benchmark/runs.py` (`prepare-runs`, `check-isolation`) | tests `test_runs.py`; local run repos built | Implemented; remote check pending |
| 5 | Record what could not be controlled (old PR search, cross-repo learning) | R step 2, E | Disable shared learning where possible; record settings and unknowns | `PROTOCOL.md` §5–6, `docs/providers.md` | — | Implemented (settings recorded at install) |
| 6 | Reserve fresh cases if some were used for tuning | R step 2 | No tuning; all 9 cases fixed up front; plus a held-out change | `PROTOCOL.md` §4, case H1 | manifest pins | Verified |
| 7 | Define the unit of observation; retries/redelivery collapse to one attempt; repeats identifiable | E | Attempt key + idempotent register/transition/import + kinds | `benchmark/attempts.py`, `evidence.py` | `test_attempts.py`, `test_evidence.py` | Verified (synthetic) |
| 8 | Use app-only branches as the clean start | C, E | Reviewers see `pilot/base` + one `pilot/NN` commit | manifest pins `pilot/*` SHAs; `prepare-runs` | `validate` (diff hash, parent, files) | Verified |
| 9 | Same snapshot to both partners if supplied; label the source of each fact | C, E | Separate `snapshot` condition; synthetic snapshot facts labeled | manifest conditions; probes label `synthetic-snapshot` | `test_runs.PrInputs` | Implemented; not run |
| 10 | Score checkable claims: correct, duplicate, unsupported, missed, unanticipated valid | E | Five judgments; unexpected confirmed tracked | `private/RUBRIC.md`, `benchmark/scoring.py` | `test_scoring.py` | Verified (synthetic) |
| 11 | Quiet review on a correct change ≠ tool that never finished | E | `completed` needs a completion item; failures excluded from misses | `attempts.transition`, `scoring` | tests for zero-findings, failed, quota | Verified (synthetic) |
| 12 | Keep raw comment and reason for each score; grade blind where practical | E | Raw store; verbatim quotes; blind grade sheet | `evidence.py`, `findings.py`, `report.grade_sheet` | tests | Verified (synthetic) |
| 13 | Provider × case table with completed, quota stops, errors, unattempted | R step 4, E | Matrix per condition with status cells | `benchmark/report.py` → `results/coverage.md` | `test_report_cli.py` | Implemented; real data pending |
| 14 | Report distinct providers, cases, completed pairs, repeats separately | R step 4 | Header counts + separate repeats section | `report.py` | tests | Implemented |
| 15 | Compare providers on shared cases | R step 4, E | Shared-case table only over cases graded for all | `scoring.shared_cases` | test | Implemented |
| 16 | Start with two providers, add as many as allowances permit | R | Proofline + Greptile; CodeRabbit optional | manifest providers | — | Pending authorization |
| 17 | Run CI, deploy a known revision, verify, save workflow link and receipt, delete the stack | R step 3, A | Official `aws.yml` dispatch from the private copy | none needed (official workflow) | — | Pending authorization (AWS account, OIDC roles) |
| 18 | Trace one commit: PR → CI → AWS deploy → verified invocation | R "What we look for" | Evidence chain in REPORT.md | — | — | Pending authorization |
| 19 | Show how to add the next provider, run cases, recover, trace a score | R | README operator guide | `README.md` | commands executed in this session | Implemented |
| 20 | Open a PR in the private working repo with code, rerun instructions, coverage table, short report | R "Submit" | `docs/PR_DESCRIPTION.md` ready | — | — | Pending authorization |
| 21 | Pick one result: commit → original comment → verified behavior → score | R "Submit" | REPORT.md walkthrough | template in REPORT.md | — | Pending real review |
| 22 | Explain one limitation that could change the conclusion | R "Submit" | REPORT.md limitations | `REPORT.md` | — | Implemented |
| 23 | Give the hiring team read access to the PR and evidence | R "Submit" | Hiring team usernames are not published | `docs/SUBMISSION_CHECKLIST.md` | — | Pending: recipient identity unknown |
| 24 | Install Proofline on your own GitHub **organization** and run a real review; evaluate feedback | J | The account has no org today; one must be created | `docs/AUTHORIZATION_CHECKPOINT.md` | — | Pending authorization |
| 25 | Narrated screen walkthrough, **max two minutes** | J | Script of 90–115 s | `docs/VIDEO_SCRIPT.md` | — | Script ready; recording is the candidate's |
| 26 | Email intern-applicants@proofline.sh with subject, PR and video links, GitHub username, intro, location, availability | J | Candidate sends it; never automated | `docs/SUBMISSION_CHECKLIST.md` | — | Not started (candidate's action) |
| 27 | Understand and be able to explain the code | J | Interview guide grounded in the code | `docs/INTERVIEW_GUIDE.md` | — | Implemented |
| 28 | Aim for $0 out of pocket; stop at free limits | R | Quota → `quota_limited`; no card | PROTOCOL §7 | — | Policy set |

## Conflicts between my brief and the official instructions, and how they were resolved

| Brief said | Official source says | Resolution |
|---|---|---|
| Start with two cases | Coverage across the eight cases; don't tune on evaluation cases | All nine cases fixed now; cases 01–02 run first as stage 1 (PROTOCOL §4) |
| Video 90–115 s | No more than two minutes | 90–115 s satisfies both |
| A private template repo "may" be needed | R step 1 says to make one; J requires an org for Proofline | Org + private template copy are in the authorization checkpoint |
| Rubric must never appear in a reviewed repo | Hiring team must audit grading; J wants Proofline to review *your* PR | Rubric stays in the working repo; measured runs use separate run repos and finish before the working repo is pushed or reviewed (PROTOCOL §5) |
| Suggested `benchmark-workspace/official-starter/` layout | R: "Keep the benchmark implementation and your report in your own copy of the starter" | The harness lives inside the starter copy |
