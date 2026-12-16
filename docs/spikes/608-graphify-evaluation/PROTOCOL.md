# PROTOCOL — #608 Graphify evaluation

Frozen methodology for the supplier/adapter spike. Distinct from [#734](https://github.com/mahmoudazaid/Kernector/issues/734) product GO/NO-GO.

## 1. Hypothesis

OSS Graphify CLI can supply code-usage evidence for [#731](https://github.com/mahmoudazaid/Kernector/issues/731) at ≥70% file/test recall on a frozen 20-case public corpus, versus #375 matchers alone, without leaking post-merge outcomes into predictors.

## 2. Access

| Surface | Mode |
| --- | --- |
| OSS CLI (`graphify` / package `graphifyy`) | Primary (Access C) |
| Hosted MCP / Jira connectors | Only with credentials + indexed repos; else `unverified` |
| Sourcegraph (`SG`) | Only when executable with comparable pins; else `blocked` |

Unknown yes/no answers → **no** (ticket / ADR 0017 §4.1).

## 3. Corpus

| Item | Value |
| --- | --- |
| Budget | Exactly **20** eligible merged PRs |
| Pairs | Two public producer/consumer pairs |
| Candidates | `stripe/openapi`↔`stripe/stripe-python`; `openai/openai-openapi`↔`openai/openai-python` |
| #371 fixtures | Harness validation only — not measured recall |
| Window | `created:2023-01-01..2025-06-30` (producer OpenAPI repos exist) |
| Sort key | `closed_at` ascending, tie-break `pr_number` |

### Eligibility

Include consumer PRs that touch API call sites, client wrappers, or API-related tests for the producer surface.

Exclude: pure docs, CI-only, dependency bumps without call-site change, formatting-only, generated SDK regen-only (unless regen is the sole consumer signal — mark separately), unrelated refactors, unreconstructable planning inputs.

### Freeze

`data/eval/spikes/608/cases/manifest.json` must be `status=frozen` **before** any baseline evaluation. Replacements and exclusions are recorded in the manifest.

## 4. Planning-time inputs

Predictors may see only:

- Planning story / requirement text (as of planning)
- Producer contract snapshot at **pre-change** SHA
- Consumer tree at **pre-change** SHA
- Statement of producer/requirement change without future consumer file lists

Forbidden: post-merge diffs, changed-file lists, GT, scores, decision labels.

## 5. Ground truth

Not “all files in the PR.” Independently curate `affected_files` / `affected_tests`; record exclusions + reasons and disagreements. Dual distinct reviewers required for `dual_reviewed` / `frozen`.

## 6. Baselines

| Id | Meaning | #734 map |
| --- | --- | --- |
| FO | Filename-overlap heuristic (**not** #375 production matchers) | (local proxy) |
| G | Graphify-only | Config **C** |
| G+FO | Graphify + filename-overlap | Config **B** (assist proxy) |
| SG | Sourcegraph | optional |

Issue #608 asked for Graphify **plus Kernector's matchers**. This spike did **not**
run `packs/software_delivery/relationship/matchers/`; FO is an explicit proxy so
metrics are not mislabeled as M375. A follow-up must measure real #375 matchers
before claiming matcher-assisted production readiness.

## 7. Metrics & gates

Report per baseline, per-pair, aggregate: Recall, Precision, Precision@K (K=10), file/test recall, evidence correctness, coverage, abstention, latency/cost, Wilson 95% CIs, n / numerator / denominator.

Prediction lists for FO, G, and G+FO are each capped at the same path budget
`k` (default 25). When a consumer tree has fewer than `k` Python files, cap at
the tree size so a baseline cannot report more paths than exist. Interpret
recall against that capped `k` — large `k` relative to a small repo inflates
chance recall and must not be read as production accuracy.

Primary gate (aligned with #608): **G+FO** recall ≥ 0.70 → recommend Graphify-assisted
default for #731 only after FO is replaced by measured #375 matchers (or owner
approves the proxy). Report **G** separately for Config C readiness.

Never unconditional GO when critical security checks fail (checks 1–3 each need a
**measured yes**), leakage controls fail (graphs must be at `consumer_pre_sha`),
or denominators are incomplete.

n=20 is a spike sample — not production accuracy proof.

## 8. Seven checks

Record for each: answer, evidence_tier, surface (`cli`|`hosted`|`n/a`), availability_status (`unsupported`|`unverified`|`blocked`|`not_applicable`|`measured`), sources. Never infer hosted Jira from CLI.

## 9. #734 handoff

Export readiness under `deliverables/handoff_734/` — do **not** declare #734 product GO/NO-GO.

## 10. Architecture

Eval code under spike trees only. No production imports of experimental Graphify modules. No credentials in tracked artifacts.
