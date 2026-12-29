# Authorization checkpoint: every external action, in order

Nothing below has been done. Each step is outward-facing (it creates resources, installs
third-party apps, publishes or spends quota), so each needs the account owner's explicit go.
Steps marked **[Claude can run]** can be run from this machine with the signed-in `gh` CLI once
you say so. Steps marked **[you]** need your browser session, consent screens or account
credentials.

**Order matters for answer-key isolation:** steps 1–9 (the measured reviews) finish before
step 10 pushes this working repository, because it contains `private/`.

| # | Action | Who | Cost | Privacy effect | Verify | Roll back |
|---|---|---|---|---|---|---|
| 1 | Create a GitHub organization | you | $0 (Free plan) | New org under your account | `gh api user/orgs` lists it | Org settings → Delete |
| 2 | Private copy of the starter in the org (template) | you, or Claude | $0 | Copy of public code only | repo page shows Private | Settings → Delete repository |
| 3 | Push two run repositories | Claude can run | $0 | App code only (no harness/answers) | `check-isolation` | delete repos |
| 4 | Install Proofline on run repo 1 only | you | $0 (free month starts at first install) | Proofline reads that repo | app shows 1 repo | uninstall app |
| 5 | Install Greptile on run repo 2 only | you | $0 (Starter credits) | Greptile reads that repo | app shows 1 repo | uninstall app |
| 6 | Record bot logins and settings | Claude can run | — | — | `validate` | git revert |
| 7 | Stage 1: open PRs for cases 01, 02 in both repos | Claude can run | 4 reviews | PR text is official case text | review posted / window | close PRs |
| 8 | Stage 2: remaining 7 cases | Claude can run | 14 reviews | same | same | close PRs |
| 9 | (Optional) CodeRabbit, snapshot condition | you + Claude | trial; no card | — | — | uninstall |
| 10 | Push working repo, open the submission PR | Claude can run | $0 | private repo; contains rubric | PR URL | close PR |
| 11 | Add the working repo to Proofline, get a real review of your PR | you | 1 review | Proofline reads the whole working repo | review posted | remove repo from app |
| 12 | AWS: roles stack, deploy, verify, delete | you (credentials) + Claude | ~$0 within free usage/credits | Lambda in your account | workflow logs; `describe-stacks` absent | `delete` operation, delete roles stack |
| 13 | Grant the hiring team read access | you | $0 | they see the whole private repo | collaborator list | remove collaborator |
| 14 | Record video, send application email | you | $0 | — | — | — |

## Step details

### 1. Organization (required by the careers page: "Install Proofline on your own GitHub organization")
github.com → your avatar → **Your organizations** → **New organization** → **Free** → name it
(for example `ahmad-joker-lab`) → "My personal account" → skip inviting members.
Today `gh api user/orgs` returns nothing for your account. If the gh token lacks `read:org`, run
`gh auth refresh -s read:org,admin:org` so steps 2–3 can be scripted.

### 2. Private working copy
https://github.com/prooflinedev/ai-review-benchmarks → **Use this template** → **Create a new
repository** → Owner = your org, name `ai-review-benchmarks`, **Private**, leave "Include all
branches" **unticked**. The template copy gets a new commit SHA (expected). The benchmark branch
is pushed to it only in step 10.

### 3. Run repositories [Claude can run]
```sh
python -m benchmark prepare-runs --provider proofline --repo-name scheduled-reports-1 --owner <org>
python -m benchmark prepare-runs --provider greptile  --repo-name scheduled-reports-2 --owner <org>
```
(Delete the existing `runs/` folder first. It was prepared with owner `OWNER`.) Each plan file
lists the exact `gh repo create --private` and `git push` commands. After pushing, run
`python -m benchmark check-isolation runs/<repo>.plan.json` and expect `isolation OK`.

### 4. Proofline
https://proofline.sh/free-code-review/start/ ("Start free with GitHub") → install the GitHub App
on **your org** → **Only select repositories** → `scheduled-reports-1`. The free month runs from
this first installation, so do it when you can run step 7 the same day. In Proofline's
settings, note the review mode and any memory or learning option, and turn learning off if
offered. Send me the bot's GitHub login once it posts (or I read it from the first review).

### 5. Greptile
https://app.greptile.com/signup → sign in with GitHub → install the app on **your org** →
**Only select repositories** → `scheduled-reports-2` → choose the free **Starter** plan, with
**no card**. Before step 7, confirm in Greptile's UI that Starter reviews private repositories.
If it doesn't, stop: Greptile is then "blocked: plan excludes private repos" and we pick another
provider.

### 7–8. Measured reviews [Claude can run, after you say go]
For each case in order (01, 02, then 03–08, H1): `register` → `gh pr create` (from the plan) →
`transition … in_progress --started-at <PR created_at>`. Then wait up to 120 minutes →
`import-review` → `completed` / `timed_out` / `failed` / `quota_limited`. I do not reply to or
mention the bots. If a provider reports a quota stop, that provider stops there.

### 10–11. Submission PR and Proofline on your own work
Push branch `benchmark` (and `heldout/H1`) to the private copy. Open the PR from
`docs/PR_DESCRIPTION.md`. In Proofline's GitHub App settings, add `ai-review-benchmarks` to the
selected repositories. Its review of this PR is the "use Proofline on your work" requirement,
reported in REPORT.md §"Response to Proofline". It is not a benchmark observation.
Privacy: Proofline can then read `private/`. That's acceptable only because the measured runs are done.

### 12. AWS trace (follows the official docs/aws.md and docs/github-aws.md)
- **You:** an AWS account (Free plan / credits), AWS CLI v2 installed (not installed on this
  machine today), and `aws sts get-caller-identity` working with short-lived admin
  credentials. Region `us-east-1`. Create an AWS Budget alert at $1 first.
- **Claude can run (with your credentials in the shell):** the roles stack
  (`ai-review-bench-github`) and `gh variable set` commands from docs/github-aws.md. Then
  `gh workflow run aws.yml --ref main -f operation=deploy`, saving the run URL, commit and
  verified response, then the `delete` operation, then `aws cloudformation describe-stacks`
  to show the stack is gone, then deleting the roles stack.
- **Which commit:** `aws.yml` deploys only from `main`. To trace "PR → CI → deploy", the
  cleanest chain is a small PR into `main` (for example the change prompted by Proofline's
  review), its `check.yml` run, merging it, then deploying that merge commit. Merging is your
  call. Alternatively deploy `main` as-is and state that the deployed commit did not come
  from a PR.
- **Resources created:** one Lambda function and one log group (1-day retention) in the
  `ai-review-bench` stack; two IAM roles in `ai-review-bench-github`; possibly the account-wide
  GitHub OIDC provider. Keep that provider if other projects use it.
- **Cost:** a few invocations of a 128 MB Lambda and one short log group. Expected to fall
  within free usage or credits, **but deleting the stack does not guarantee $0**. Check
  Billing afterwards.

### 13. Hiring-team access
Neither the README nor the careers page names the GitHub accounts to invite. Don't guess.
Options: ask in your application email which account should get read access, or share it
once they reply. The working repo contains `private/` (rubric, answer key, grades), which
the reviewers *should* see. It contains no secrets: a `git grep` for AWS access key IDs, GitHub tokens and private-key
headers found none on 2026-12-05. Re-run it before granting access.

### 14. Video and email
Script: `docs/VIDEO_SCRIPT.md` (two-minute limit). Email checklist: `docs/SUBMISSION_CHECKLIST.md`.
I will not send the email.
