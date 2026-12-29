# AI review benchmark on the Proofline starter

A small, reproducible harness for comparing AI pull request reviewers on identical, pinned
changes to Proofline's [starter application](docs/report-service.md). It answers one
question: **on the same PR with the same information, which verified correctness problems
does each reviewer raise, and which of its claims does verification contradict?**

The original challenge text is in [docs/CHALLENGE.md](docs/CHALLENGE.md). The application,
the eight cases, the CI check and the AWS deployment are the starter's own and are unchanged.

> **Status (2026-12-05):** the harness, ground-truth verification, protocol and tests are
> complete and verified locally. **No real reviewer has run yet.** That needs a GitHub
> organization, two GitHub App installations and pushes, which wait for the account owner's
> authorization ([docs/AUTHORIZATION_CHECKPOINT.md](docs/AUTHORIZATION_CHECKPOINT.md)).
> The results table in [REPORT.md](REPORT.md) is therefore empty, not estimated.

## Withheld until the measured reviews finish

This public repository omits the files listed in
[experiment/withheld.json](experiment/withheld.json): the rubric and answer key (`private/`), the
ground-truth evidence (`evidence/verification/`), the probes (`benchmark/probes.py`), the
protocol, the report and progress log, and docs that discuss case outcomes. AI reviewers
that read public GitHub could otherwise learn the answers before they are tested.

Each withheld file's SHA-256 is published now, as a commitment. When the files are released
after the reviews, anyone can check that the protocol, rubric and answer key were not
changed after seeing results. `python -m benchmark validate` already checks the frozen ones
against `experiment/freeze.json`. Until then, `verify-cases` cannot run from this repository,
because it needs the probes.

## How it works

```
experiment/manifest.json   pinned cases (base/head SHA, diff hash, PR title/body hashes), conditions, providers
benchmark verify-cases     probe base and head of every case → evidence/verification/   (ground truth)
private/                   rubric + expected issues (never in a reviewer-visible repo)
benchmark prepare-runs     build a private run repo per provider: main=base, one branch per case
        ── PR opened on GitHub; reviewer runs ──
benchmark register/transition   resumable attempt log (experiment/attempts/)
benchmark import-review    original reviewer output → evidence/raw/<attempt>/ (write-once, idempotent)
benchmark normalize        findings that quote the raw text verbatim (experiment/findings/)
benchmark grade-sheet      blind sheet; judgments go to private/grades.json
benchmark report           results/coverage.md + results/summary.json
```

| Path | Responsibility |
|---|---|
| `benchmark/manifest.py` | Load and validate the manifest; check pins against git; check freeze hashes |
| `benchmark/probes.py`, `verify.py` | Behavioral probes per case; base vs head in isolated worktrees; local run of the official CI smoke |
| `benchmark/runs.py` | Build reviewer-visible run repositories; isolation check (local and on GitHub, read-only) |
| `benchmark/attempts.py` | Attempt key, states, transitions, retries/repeats, review window, lock |
| `benchmark/adapters.py` | GitHub (reviews, inline comments, issue comments) and manual-export adapters |
| `benchmark/evidence.py` | Raw evidence store: payload first, one file per item, versions for edits, late flag |
| `benchmark/findings.py` | Normalization file format and traceability checks |
| `benchmark/scoring.py` | Counts, exclusions, precision/recall with N/A, shared cases, blind-label resolution |
| `benchmark/report.py` | Deterministic coverage report; blind grade sheet |
| `benchmark/store.py` | Atomic writes, write-once files, content hashes, lock files |
| `scripts/baseline.py` | Runs the starter's documented commands and CI check; saves outputs and exit codes |
| `tests/` | 86 `unittest` tests; fixtures under `tests/fixtures/` are synthetic and labeled |

Python 3.10+ and Git are the only requirements. Like the starter, the harness uses only the
standard library: there is nothing to `pip install`.

## Verified workflow (every command below was run on 2026-12-05)

```sh
git clone <your private copy> && cd <it>
git remote add upstream https://github.com/prooflinedev/ai-review-benchmarks.git
git fetch upstream '+refs/heads/pilot/*:refs/remotes/upstream/pilot/*'   # pinned case commits

python scripts/baseline.py --out baseline-rerun   # starter commands + CI smoke; the committed
                                                  # evidence/baseline/ is the original record, never overwritten
python -m unittest discover -s tests -t .
python -m benchmark validate          # manifest structure, git pins, freeze hashes
python -m benchmark verify-cases      # ground truth → evidence/verification/case-*.json
python -m benchmark prepare-runs --provider proofline --repo-name scheduled-reports-1 --owner <org>
python -m benchmark status
python -m benchmark report --print
```

The held-out case H1 is a local commit (`heldout/H1`). To reproduce it byte-for-byte, see
`experiment/heldout/H1/change.patch`. It is committed with the same fixture identity and date
as the official pilot commits, which gives SHA `7a7eef60117dd9cc735605e50642d9eee38a5734`.

On Windows, use `python` instead of `python3`.

## Running a reviewer (needs authorization; not yet executed)

For each provider, after its GitHub App is installed on its run repository only:

```sh
# push the prepared run repo, then check nothing but app files and pinned commits are visible
python -m benchmark check-isolation runs/scheduled-reports-1.plan.json
# per case: register, open the PR (command in the plan file), start the window at the PR's created_at
python -m benchmark register --provider proofline --case 01
gh pr create ...                                        # from runs/<repo>.plan.json
python -m benchmark transition proofline.01.b4225774.code-only.r1 in_progress \
    --reason "PR opened" --pr-url https://github.com/<org>/scheduled-reports-1/pull/1 --started-at <created_at>
# after the reviewer posts (or the 120-minute window closes)
python -m benchmark import-review proofline.01.b4225774.code-only.r1
python -m benchmark transition proofline.01.b4225774.code-only.r1 completed \
    --reason "review posted" --evidence github-review-<id>
python -m benchmark normalize proofline.01.b4225774.code-only.r1        # draft; edit by hand
python -m benchmark normalize proofline.01.b4225774.code-only.r1 --check
python -m benchmark grade-sheet                                          # blind; grade into private/grades.json
python -m benchmark report
```

Other outcomes: `transition <id> failed|quota_limited|timed_out|blocked --reason "..."`.
A retry after a failure is `register ... --run-id r2 --kind retry --of <id>`. An intentional
re-review is `--kind repeat --of <id>`.

## Recovering from an interruption

Every write is atomic (temp file + `os.replace`), and every step is idempotent, so the
recovery procedure is: **run `status`, then re-run the step that was interrupted.**

- Re-running `register` with the same key returns the existing attempt.
- Re-running `transition` to the current state is a no-op. A redelivered webhook therefore
  changes nothing.
- Re-running `import-review` skips items already stored (matched by content hash), writes the
  missing ones, and stores provider edits as `.v2` without touching the first response.
- Leftover `.*.tmp` files are ignored. A leftover `.<attempt>.lock` file after a crash is
  named in the error message and can be deleted once no command is running.
- `status` flags attempts whose review window has closed.

## Adding a reviewer

1. Add an entry under `providers` in `experiment/manifest.json` with its bot login(s), plan
   and settings. This section is deliberately outside the freeze hash.
2. `prepare-runs --provider <name> --repo-name scheduled-reports-<n>`, push, install the app
   on that repo only, and run `check-isolation`.
3. Run the same cases with the same commands. Reviewers that do not post on GitHub can be
   captured with `import-review --adapter manual --from-file export.json` (keep the original
   export and note its provenance). A new source format is one class with a `parse` method in
   `benchmark/adapters.py`.

## How grading works

`private/RUBRIC.md` (frozen before any review) defines what a finding is and the five
judgments (confirmed, false positive, duplicate, context-dependent, unverified). It also
fixes how findings match the verified expected issues in `private/expected.json`. A miss
counts only for a completed review. Failed, quota-limited, timed-out and unattempted pairs
are shown in the table but never counted as misses. Rates are N/A when their denominator is
zero. There is no composite score.

## Pending

See [PROGRESS.md](PROGRESS.md) and [docs/AUTHORIZATION_CHECKPOINT.md](docs/AUTHORIZATION_CHECKPOINT.md):
GitHub organization and private copy, provider installs, the measured reviews, the AWS
deployment trace, the PR, and hiring-team access.
