# Seven-check matrix — #608

| # | Surface | Answer | Tier | Availability | Notes |
| --- | --- | --- | --- | --- | --- |
| 1 | cli | no | declared | not_applicable | CLI does not provide Jira DC connector; hosted unverified (no creds). |
| 1 | hosted | no | declared | unverified | No hosted credentials/indexed repos in this spike; unknown→no. |
| 2 | hosted | no | declared | unverified | Hosted-only; fail closed without runtime. |
| 3 | hosted | no | declared | unverified | Hosted-only; fail closed without runtime. |
| 4 | cli | yes | runtime_verified | measured | CLI exposes update/watch; local rebuild path verified via help + update probe. |
| 5 | cli | yes | runtime_verified | measured | update_rc=0; nodes=3 |
| 6 | cli | yes | runtime_verified | measured | CLI package version 0.9.130 @ 27692ddcecec0e183315329e8f418a7c1ff62244; Apache-2 |
| 6 | hosted | no | declared | unverified | Hosted pricing not runtime-proved. |
| 7 | cli | no | declared | measured | CLI indexes existing code; no evidence it predicts files before code exists. unk |
