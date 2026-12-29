<!-- Draft. Not yet opened as a PR. Replace every PENDING marker with real links before opening. -->

# A reproducible benchmark for AI pull request reviewers

## Problem

Comparing AI reviewers is only meaningful if each one sees the same change with the same
information, its first answer is captured unaltered, and every score traces back to a claim
that was checked against real behavior. This PR adds a small harness that does that for the
starter's cases.

## Research question and scope

On identical, pinned PRs, which **verified** correctness problems does each reviewer raise,
and which of its claims does verification contradict? Scope: nine changes (the eight official
cases plus one held-out change), one application, a `code-only` condition (plus an optional
`snapshot` condition for cases 04–06). Protocol: `PROTOCOL.md`, frozen before any review.

## What's in the PR

- `benchmark/`: standard-library Python CLI (`python -m benchmark --help`): manifest
  validation against git, behavioral probes on base and head, run-repository builder and
  isolation check, resumable attempt log, write-once raw evidence import (GitHub and
  manual), verbatim-quote normalization, scoring with N/A rates, deterministic report,
  blind grade sheet.
- `experiment/`: pinned manifest, freeze hashes, held-out case.
- `evidence/`: baseline and verification records. `results/`: generated coverage table.
- `private/`: rubric and expected issues. Never present in any reviewer-visible repository.
- `docs/`: traceability, providers, engineering review log, authorization checkpoint,
  interview guide. The original challenge README moved to `docs/CHALLENGE.md`.
- No application, case, CI or AWS file is changed.

## Architecture rationale

JSON files plus atomic writes instead of a database: one operator, tens of attempts,
diffable evidence. Idempotent commands instead of a job runner: recovery is "re-run the
step". Manual normalization guarded by a verbatim-quote check instead of an LLM grader:
every judgment is a human, auditable decision.

## Test evidence

- `python -m unittest discover -s tests -t .` → 86 tests, OK
- `python -m benchmark validate` → manifest OK, git pins OK, freeze OK
- `python -m benchmark verify-cases` → base passes every probe; head behavior per case in REPORT.md
- `python scripts/baseline.py` → starter commands and CI smoke all exit 0
- Fresh-clone rerun reproduces `evidence/verification/` byte-for-byte
- CI on this PR: PENDING (link to the `check.yml` run)

## Reproduce

See README, "Verified workflow".

## Results

PENDING: provider × case table from `results/coverage.md` once the measured reviews run.
Real numbers only; unattempted pairs stay marked as unattempted.

## Known limitations

Public cases (possible familiarity), unknown provider internals, single run per pair, one
grader, synthetic snapshots for 04–06. Details in REPORT.md.

## Deployment

PENDING: `aws.yml` run URL, deployed commit, verified response, delete run, absence check.

## Changes after Proofline's review of this PR

PENDING: written only after the review exists.

## Remaining work

Measured reviews, grading, deployment trace, repeat runs (next experiment in REPORT.md).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
