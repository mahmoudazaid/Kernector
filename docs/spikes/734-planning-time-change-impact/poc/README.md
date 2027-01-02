# PoC adapters (#734 / #733)

Evaluation-only orchestration against landed Kernector capabilities. Production Graphify adapters stay in #731.

| Module | Role |
| --- | --- |
| `eval_context.py` | Immutable `EvalRunContext` (workspace/project/cutoff/pins) |
| `relationship_filters.py` | Allowlisted relationship filter keys |
| `impact_reasoner.py` | Wraps `AskKnowledge.execute` with impact-identification prompt |
| `runner.py` | Config A: assemble + relationships + ask + citation validation |
| `config_d/` | Config D: promptless oasdiff ingest/compare on an explicit revision pair |
| `config_e/` | Config E: Config D evidence plus Config A ask and citations |
| `config_g/` | Config G: fail-closed stub; live path requires a recorded external session |

- **In scope:** Configs **A**, **D**, **E**, and fail-closed **G**.
- **Out of scope:** Production Graphify B/C (`#731`), competitor F execution, simulated G/F scores.
- Config D never reads `ground_truth/` and does not invent core-dimension impacts.
- Config E confirmed findings require citation validation.
- Exploratory and acceptance modes must not be mixed.
- AI entrypoint: existing `build_ask_knowledge` → `AskKnowledge.execute` only (no new production ports).
