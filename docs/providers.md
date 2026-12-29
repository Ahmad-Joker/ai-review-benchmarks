# Reviewer providers: offers checked on 2026-12-05

Read from each provider's public pricing page in a browser on 2026-12-05 (UTC). These are
paraphrased summaries, not quotes. Re-check before running: offers change.

| Provider | Offer read on the page | Private repos? | Risks to the experiment | Status |
|---|---|---|---|---|
| **Proofline** ([pricing](https://proofline.sh/pricing/)) | New organizations get one calendar month of hosted code review from their first GitHub App installation, for the repositories they select, with no card needed. The BYOK plan says the first 25 hosted private reviews are free. | Yes, per the pricing page. The trial text names private and public repositories. | The month starts at first installation, so install only when ready to run. Treat 25 private reviews as the safe budget: 9 measured + 1 own-PR review = 10. | Selected (required by the careers page) |
| **Greptile** ([pricing](https://www.greptile.com/pricing)) | Starter is free: 1 active developer, 50 credits a month, base review = 1 credit, unlimited repositories. Learning and cross-repo context are listed only on Pro. | Not stated explicitly on the page ("unlimited repositories"). **Verify at signup.** | 9 base reviews = 9 credits. Starter has no cross-repo context, which suits isolation. | Selected as the independent reviewer |
| **CodeRabbit** ([pricing](https://www.coderabbit.ai/pricing)) | 14-day trial of paid plans. All plans list "Learnings" (context from prior PRs) and "agent learns from your feedback". | Not stated on the page. Card requirement not stated. | Learnings could carry context between PRs in a run: disable it and record that. A trial may auto-bill: do not add a card. | Optional third; unattempted unless no card is needed |

What is **not** known and is recorded as unknown in the results: model identity and
version, temperature, prompt, and any server-side memory not exposed as a setting.

The official README also names Greptile, CodeRabbit and Proofline. Other candidates such as
Qodo were not checked; adding one needs no code change (see README, "Add a reviewer").
