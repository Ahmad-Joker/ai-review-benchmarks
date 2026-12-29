# Submission checklist

From the careers page (read 2026-12-05) and the README's "Submit your work". Tick only what
is actually done.

## Before granting access
- [ ] Measured reviews complete; `results/coverage.md` regenerated from real records
- [ ] REPORT.md: walkthrough, Proofline response and deployment sections filled with real links
- [ ] Every link in REPORT.md and the PR opens (check while logged out, where possible)
- [ ] Secret scan: `git grep -I -n -E "AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY"` returns nothing
- [ ] `python -m unittest discover -s tests -t .` and `python -m benchmark validate` pass on the PR branch

## Access (the README asks for read access to the PR and its evidence)
- [ ] Find out which GitHub account(s) the hiring team wants invited. Neither page names
      one, so ask in the email rather than guess.
- [ ] Repo → Settings → Collaborators → Add people → **Read** role, for that account only
- [ ] The run repositories (`scheduled-reports-*`) hold the original reviewer comments.
      Invite the same account with **Read**, or rely on the raw copies in `evidence/raw/`
      and say which.
- [ ] Do not add them to the organization itself (that grants more than needed)

## Video (two minutes maximum)
- [ ] Recorded from `docs/VIDEO_SCRIPT.md`, showing only real, completed results
- [ ] Uploaded as unlisted; link opens without sign-in

## Email (you send it; never automated)
- [ ] To: intern-applicants@proofline.sh
- [ ] Subject contains "Software Engineering Intern"
- [ ] PR link and video link
- [ ] GitHub username: the account used to sign in to Proofline (Ahmad-Joker, if that is the one)
- [ ] Brief introduction, location, availability for a 3–6 month full-time internship
- [ ] Question: which GitHub account should receive read access
