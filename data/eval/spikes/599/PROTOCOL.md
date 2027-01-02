# Shared Evaluation PoC Protocol — #599

**Version:** 0.1.0 · **Status:** Draft, not frozen · **ready_for_vendor_poc_compare:** false

Owner: #599; consumers: #680 (Langfuse), #681 (LangSmith). [Governing issue](https://github.com/mahmoudazaid/Kernector/issues/599). Structure approved by the product owner; final PO-1 and execution authorization remain pending.

## 1. Scope and objectives
Compare evaluation platforms for answer quality, reliability, reusable evaluation and commercial deployment. Separate Judge model quality from platform capability. Select Langfuse, LangSmith or neither. No production integration or experimental code on main. Apply ADRs 0001, 0006, 0014, 0015, 0016 and 0017; verify current accepted revisions before execution.

## 2. Baseline and versioning
Both independent worktrees start from the same frozen commit on `spike/599-evaluation-platform`; record SHA (pending), dependency locks, environment and hardware. Audit legacy evaluation integrations, tracing, configuration, dependencies and results; remove active legacy paths before freeze, exclude historical results. Use isolated projects and credentials. Record SHA-256 of every frozen input; changes require PO approval and rerun of affected experiments.

## 3. Evaluation datasets
Use the shared anonymized ShopNova corpus at `data/eval/datasets/shopnova/v1/` (`kernector.datasets.shopnova.v1`, #734), plus #599-owned RAG questions and gold evidence, Test Design cases and atomic obligations, routing cases with expected nodes/tools/approval/outcomes, and Judge calibration under `data/eval/spikes/599/`. Resolve all work-item and attachment references through `dataset_ref.json` → the shared dataset path, loading ShopNova with `data/eval/shared/loaders/dataset.py`. Do not keep a second ShopNova corpus under this spike. While this protocol remains Draft, keep the spike-owned case and gold copies and review the draft packages at `data/eval/benchmarks/rag/shopnova_599/`, `data/eval/benchmarks/test_design/` and `data/eval/benchmarks/judge_calibration/` without regenerating answers. Those packages are review candidates, not approved ground truth. Keep the #102/#106 RAG suite at `data/eval/benchmarks/rag/` independent of the 135-case ShopNova draft package. Verify inventory, versions, attachment hashes, references and human review before freeze. The shared corpus contains 589 work items; observed corpus SHA-256 is `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` with `integrity_status=corpus_hash_drift_awaiting_reapproval` (prior approved `5dcef253a29f…`). The local calibration file currently contains 30 cases, not the approved 800. Expand to 400 hallucination-positive and 400 negative cases; ensure at least 400 applicable human-reviewed cases per Judge metric, which may overlap across metrics. Use diverse evidence, track source clusters, avoid treating paraphrases or paired cases as independent, separate pilot from held-out calibration. Do not label generated cases human-reviewed without actual review. Balanced calibration is not an estimate of production prevalence. Do not treat #734 Change Impact Analysis cases as substitutes for #599 RAG/Test Design/routing workloads.

Local input snapshot (not a frozen repository manifest):

| File | SHA-256 |
|---|---|
| Shared `data/eval/datasets/shopnova/v1/corpus.json` (observed) | `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` |
| `decision_matrix.json` (v1.4.0) | `763e554b03c558fc3bcfbc049fda440f9d6f3abcb036f68b977a5eadfbf05a0c` |
| `model_config.json` | `c1a671293032e6682ef61d061361f4ccaada25509d2eec64b6b9b9359797c750` |
| `judge_prompts.json` | `f2a82ab1c4216c34c5f4713e53d812ed16104f49ede9e0ab7c2bc0ec2d7d9f22` |
| `evaluation_rubrics.json` | `adb1fbd05d80273b4c196051b8f0384feb94b9181f33cbc7e61c277050f867f8` |
| `judge_calibration_cases.json` | `7c4ac6c0a78eb2e2520b42285263914a037cd76261c55a543c1c8abe47225261` |
| `test_design_cases.json` | `4ed33d866e38d168653cfc64404f0ecdd5b49324c5a943577807a4e4f33edc77` |
| `test_design_gold_labels.json` | `837310215e7d80f97976ef4ba3a165a0a66b4eb465a39b2aaccd07cfed2de938` |
| `rag_cases.json` | `9ccf4500322d8744a7715ca9d5d37dfc9867f546511bba8751c1bf4fe6e1a459` |
| `rag_gold_labels.json` | `af9ea09205186c918ad4b21e90087b05d721f96038dddf1e88ac1e97e9bd3ec6` |

## 4. Model configuration
Use `model_config.json` v1.0.0. Approved proposed model identifiers:

| Provider | Answer | Judge |
|---|---|---|
| openrouter | `openai/gpt-5-mini` | `openai/gpt-5` |
| openai | `gpt-5-mini` | `gpt-5` |
| anthropic | `claude-sonnet-4-5` | `claude-opus-4-5` |
| ollama | `llama3.1:8b` | `qwen3:32b` |

Temperature 0 and seed 42 where supported; provider-default top-p; answer output limit 8192, Judge 4096; timeout 180 seconds; two transient retries; no fallback. Pin exact versions, upstream routing and effective parameters; verify availability, structured output, local hardware, pricing and embedding model before freeze. BYOK via environment/vault; never record keys. OpenRouter and OpenAI using the same underlying model are not distinct model families.

## 5. Judge prompts and rubrics
Use `judge_prompts.json` and `evaluation_rubrics.json` (v2.0.0 currently provisional). Shared system instructions plus metric-specific prompts, evidence-only scoring, untrusted candidate text, blinded candidate identity and human labels, no verbosity preference. Validate structured output; retain evidence references, unsupported/contradicted claims and concise rationale. Compute deterministic metrics in Kernector where feasible. Freeze all 19 metric definitions, applicability, label mappings, thresholds and scoring anchors; distinguish output quality thresholds from Judge calibration thresholds. Missing required output is failure/error, not N/A; report N/A, Unverified and Error separately. Do not expose expected labels to Judge.

## 6. Execution strategy
Run vendor-neutral calibration once for four Judge configurations, five independent runs each (800 × 4 × 5 = 16,000 hallucination case evaluations, excluding other metrics/retries). Randomize case order reproducibly; retain failures, attempts, effective settings, tokens, latency and cost. Select a qualified Judge using approved priorities: factual correctness, faithfulness, hallucination detection, consistency, then lower cost and latency; freeze tie handling before execution. Use identical answer outputs, Judge settings, prompts and datasets for both platforms; separately demonstrate live integrations. Workloads: RAG, Test Design and routing/approval traces; routing is deterministic where applicable. No claim of multi-domain validation from software delivery workloads alone.

## 7. Judge calibration

| Measure | Approved minimum |
|---|---:|
| Human exact agreement | 95% |
| Cohen’s kappa | 0.90 |
| Applicable cases per metric | 400 |
| Judge accuracy | 98% |
| Consistency | 99% |
| Hallucination precision | 98% |
| Hallucination recall | 99% |
| Independent runs | 5 |

Report per-metric confusion matrices, exact agreement, kappa, coverage, missing/invalid outputs and uncertainty. Precision = TP/(TP+FP); recall = TP/(TP+FN). Distinguish contradicted and unsupported claims; explicitly hypothetical test inputs are not asserted product behavior. Freeze accuracy definition (avoid duplicating exact agreement), consistency calculation, designated agreement run, handling of undefined kappa and missing outputs before calibration. Insufficient evidence = Unverified, not Pass. Thresholds are PO acceptance policy, not scientifically validated guarantees. If no Judge qualifies, record Fail/Unverified and continue platform comparison without production Judge approval or quality claims.

## 8. Success criteria for both PoCs
The following evidence requirements operationalize the 15 criteria in #680/#681; final mapping to matrix anchors and exact test procedures must be approved before freeze.

| Criterion | Required evidence |
|---|---|
| 1 Integration | Executable shared harness and architecture tests |
| 2 Framework independence | Isolated run without LangChain/LangGraph installed |
| 3 Provider-agnostic interfaces | Adapter boundary and replaceable contracts |
| 4 Judge/custom evaluators | Configurable Judge, custom rubric, deterministic evaluator and structured scores |
| 5 RAG evaluation | Shared RAG workload with per-metric results |
| 6 Online/offline | Demonstrate both evaluation modes or record gap |
| 7 Datasets/experiments | Versioned dataset, rerun and comparison evidence |
| 8 Portal/reporting | Screenshots and export of actual results |
| 9 API/SDK | Executable integration and documented limitations |
| 10 Human feedback | Record and retrieve feedback on evaluated cases |
| 11 Isolation/security | Positive and negative authorization tests; secret scan |
| 12 Deployment | Self-hosted execution without required vendor cloud |
| 13 Licensing | Dated primary license evidence for commercial deployment/distribution |
| 14 Cost | S1/S2 TCO, zero mandatory platform fees for MVP |
| 15 Complexity/lock-in | Measured adapter replacement, effort and limitations |

## 9. Mandatory requirements
All gates must Pass; Fail or Unverified disqualifies. Use exact pass/fail/evidence rules in the decision matrix.

- **M1 — Works without LangChain and LangGraph**: PoC evaluation recording path succeeds in an isolated environment where neither LangChain nor LangGraph packages are installed (verified via dependency freeze/lock and import failure of langchain/langgraph). Architecture boundary tests pass.
- **M2 — Needs no vendor SDK in the domain or application layers**: rg/import scan shows zero vendor SDK imports under domain/ and application/; SDK confined to infrastructure/spike adapters
- **M3 — Preserves workspace isolation and RBAC**: Executable positive and negative tests all succeed: (P) authorized principal accesses only its workspace-scoped evaluation data; (N1) unauthorized principal denied; (N2) cross-workspace read/list returns empty or 403 with no data exposure; (N3) RBAC role lacking permission cannot mutate evaluation config/results. Kernector-side enforcement may be part of the harness but platform-held data must still demonstrate isolation in the PoC project layout.
- **M4 — Can be used without exposing credentials or unauthorized sensitive workspace data**: No secrets in repo, reports, screenshots, or vendor datasets; synthetic/public data only; credential handling documented
- **M5 — Licensing supports Kernector commercial distribution and customer deployment**: License table shows redistribute/customer-deploy model allowed for required components; source URL + verification date
- **M6 — Supports configurable Judge models and multiple LLM providers**: Successful Kernector Judge execution (EvaluateRag / shared Judge path) using Kernector's configurable model/provider architecture with ≥2 genuinely different LLM providers for the judge purpose. Provider switch must change the Judge backend, not only chat.
- **M7 — Supports reusable evaluation across domain packs**: Domain-neutral contract evidence + pack-local fixture/rubric path without core edits (same bar as criterion score ≥3 evidence triad). Does not require a second pack.
- **M8 — Datasets, criteria, Judge prompts, and scoring definitions remain Kernector-owned or portable**: In-repo datasets/rubrics/prompts remain source of truth; platform stores copies or references; export demonstrated
- **M9 — Platform can be replaced without redesigning the core architecture**: Adapter boundary exists; measured replace steps do not require domain/application redesign
- **M10 — Supports reproducible evaluation with measurable results**: Same inputs + baseline SHA reproduce scores within documented tolerance; results are numeric/structured
- **M11 — Self-hosted evaluation**: Execute required evaluation workflows within customer-controlled infrastructure without mandatory vendor cloud data transfer.
- **M12 — Zero mandatory MVP licensing and distribution fees**: Verify dated commercial terms and required MVP feature path: USD 0 mandatory platform license, distribution and feature fees for Kernector and customer.

## 10. Decision matrix
Use `data/eval/spikes/599/decision_matrix.json` (version 1.4.0) pending PO-1; after approval record canonical path/version/hash. Scores 0–5 with criterion-specific evidence anchors; vendor claims alone score zero; avoid double counting.

| Dimension | Weight |
|---|---:|
| answer quality evaluation workflows | 22% |
| platform judge orchestration | 18% |
| dataset lifecycle and experiment reproducibility | 15% |
| multi provider byok model wiring | 12% |
| domain pack evaluation extensibility | 10% |
| architecture fit and migration cost | 10% |
| commercial viability and tco | 10% |
| production observability add on | 3% |

Weighted score = sum(weight × score / 5), weights expressed as fractions. Reject below 70% or any mandatory gate not Pass. Adopt with Conditions from 70% to below 80%, or at least 80% with evidenced nonmandatory remediation. Adopt at least 80% with all gates passed and no unresolved remediation. Conditional plans require owner, action, measurable acceptance criteria, milestone and verification before production. No mandatory waivers. Tie-break: architecture/migration, commercial TCO, answer-quality workflows; unresolved tie requires explicit PO decision. Select neither if neither qualifies. Recalculate all examples and validate policy consistency before PO-1.

## 11. Commercial TCO
MVP requires zero mandatory licensing/distribution/platform fees for Kernector and customers; customer pays own BYOK LLM and self-host infrastructure; Kernector pays its engineering and contractual obligations. No total TCO ceiling approved; future commercial policy changes require explicit PO approval. Verify actual licenses and prices, not marketing claims. Compare 30-day S1 (50 RAG/day × 5 metrics, 20 TD/day, 1,000 routing/day) and S2 (1,000 RAG/day × 5 metrics, 100 TD/day, 10,000 routing/day). Routing LLM cost zero is a scenario assumption to verify. Separate shared model costs, vendor-specific costs, infrastructure, support and maintenance; record payer, one-time/recurring, price URL/date, hourly rate and ±20% volume sensitivity. Token cost = tokens / pricing unit × unit price. Report cost of calibration separately. No actual prices verified yet.

## 12. Provider portability
Keep datasets, prompts, rubrics and scoring owned by Kernector. Vendor SDK only in infrastructure/spike adapters. Demonstrate export and neutral re-import, adapter replacement without domain/application redesign, record steps, elapsed engineering effort, data loss, dependencies and limitations. Run architecture boundary tests. Assess domain-neutral contracts and pack-local fixtures without core changes.

## 13. Evidence and reporting
#680 and #681 independently implement and report all 15 criteria, including failures and Unverified. Separate experimental evidence from documentation; retain commit IDs, test logs, configuration, anonymized outputs, metrics, cost workbook and screenshots.

**Layout:** #599 evaluation cases, gold labels, prompts, rubrics, matrix and this protocol under `data/eval/spikes/599/`; shared ShopNova corpus under `data/eval/datasets/shopnova/v1/` (see `dataset_ref.json`); draft review packages under `data/eval/benchmarks/rag/shopnova_599/`, `data/eval/benchmarks/test_design/` and `data/eval/benchmarks/judge_calibration/`; #102/#106 production offline harness under `data/eval/datasets/rag/v1/` and `data/eval/benchmarks/rag/`; shared loaders, schemas, validation, scoring and reporting under `data/eval/shared/`; human-facing index and PoC reports under `docs/spikes/599-evaluation-platform/` (`README.md`, `langfuse.md`, `langsmith.md`); evidence dumps under `docs/spikes/599-evaluation-platform/evidence/`; screenshots under `docs/screenshots/599-langfuse/` and `599-langsmith/`. No experimental spike runners on this branch.

Branches `spike/evaluate-langfuse` and `spike/evaluate-langsmith` from identical baseline; PRs into parent spike branch, preserve independent reproducibility. #599 consolidates in `docs/spikes/599-evaluation-platform/README.md`, selects platform or neither, records final ADR and follow-up tickets; only approved docs/ADR to main.

## 14. Final freeze and approval

- [ ] Verify clean legacy-free baseline and exact repository inventory; record SHA.
- [ ] Complete 800 hallucination cases and per-metric coverage; human review, approve and hash datasets.
- [ ] Freeze rubrics, label maps, Judge prompts, execution and statistical procedures; validate schema and pilot separately.
- [ ] Verify model versions, availability, parameters, embedding configuration, hardware and prices.
- [ ] Reconcile matrix arithmetic, examples, M1–M12 and all 15 criteria; obtain PO-1.
- [ ] Approve and freeze shared protocol and inputs; record shared Judge calibration outcome before vendor comparison (non-Pass does not imply quality approval).
- [ ] Set `ready_for_vendor_poc_compare=true` only after prerequisites and explicit PO approval; post agreed protocol as comment on #599 and authorize #680/#681.
- [ ] After both PoCs, consolidate evidence, approve ADR and close #599.

**Current blockers:** shared ShopNova corpus hash drift awaiting owner reapproval (`216d60511d5a…` observed vs `5dcef253a29f…` approved); no verified baseline SHA for the #599 branch freeze; calibration dataset incomplete; human review, model/runtime verification, final rubric/label rules, matrix PO-1 and PoC authorization outstanding. This draft does not authorize execution.
