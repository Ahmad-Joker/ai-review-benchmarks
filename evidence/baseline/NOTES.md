# Baseline (before any change to application behavior)

Captured 2026-12-05 by `python scripts/baseline.py`. Raw outputs: `commands.json`. Environment:
`environment.json`.

| Item | Value |
|---|---|
| Upstream | https://github.com/prooflinedev/ai-review-benchmarks (public, template, MIT) |
| Upstream branch / commit | `main` / `79d03777827b88aa23ee9309ebefab5f9766cd09` ("Deploy the pinned report service to an on-demand AWS Lambda") |
| App-only base | `pilot/base` / `9b5ac64ab0d3ba414c5edec1e64fcdf8b3b19a1a`; app files are identical to `main` (`git diff pilot/base main -- reports.py console.py migrations` is empty) |
| Local starting commit | same as upstream `main`; local branch `benchmark`; remote renamed `origin` → `upstream` to avoid accidental pushes |
| OS | Windows 11 (10.0.26300), Git Bash |
| Python / SQLite | 3.13.0 / 3.45.3 (docs require 3.10+ / 3.35+) |
| Git / gh | 2.56.0.windows.2 / 2.102.0 (signed in as Ahmad-Joker; no organization visible) |
| AWS CLI | not installed |
| Dependencies | none: the starter is standard library only and has no requirements file. The benchmark adds none. |

## Commands (all exit 0)

The README commands in `docs/report-service.md` against a fresh SQLite file, then the CI check
from `.github/workflows/check.yml` (`aws/deploy.py package` + `smoke`):

| Command | Exit | Output |
|---|---|---|
| `console.py schedule "Weekly orders" 1700000000` | 0 | `1` |
| `console.py work --queue reports --now 1700000001` | 0 | `1` |
| `console.py summary` | 0 | `{"delivered": 1, "pending": 0}` |
| `console.py history --limit 10` | 0 | one row, `next_cursor: null` |
| `console.py export` | 0 | header + one record (see note) |
| `console.py archive` | 0 | `[[1, "Weekly orders", 1700000000]]` |
| `aws/deploy.py package` | 0 | template written |
| `aws/deploy.py smoke` | 0 | commit `79d0377…`, `request_id: local-smoke`, receipt 101, summary 1/0 |

The upstream repository has no unit tests, linter or type-checker configuration. The CI check
above is the official baseline test.

## Pre-existing, platform-specific observation (not introduced by us)

On Windows, `console.py export` prints `\r\r\n` line endings (`od -c` shows `\r \r \n`), so a
viewer shows a blank line after each record. `csv.writer` emits `\r\n` and Windows text-mode
stdout turns `\n` into `\r\n`. It does not occur on Linux, which the CI uses. It is not
repaired, because changing application code would alter the experiment subject. It matters
when grading case 02: that change writes `\n`, which incidentally removes this artifact on
Windows (see `private/RUBRIC.md` §6).
