# PoC adapters (#734)

Config A orchestration against real Kernector capabilities only.

| Module | Role |
| --- | --- |
| `eval_context.py` | Immutable `EvalRunContext` (workspace/project/cutoff/pins) |
| `relationship_filters.py` | Allowlisted relationship filter keys |
| `impact_reasoner.py` | Wraps `AskKnowledge.execute` with impact-identification prompt |
| `runner.py` | Assemble + relationships + ask + citation validation |

- **In scope:** Config **A** only (`config="A"`).
- **Out of scope:** Graphify B/C, oasdiff D, hybrid E, competitor F execution.
- Synthetic fixtures until ShopNova evaluation authorization.
- Do **not** import ground truth from `data/eval/spikes/734/ground_truth/`.
- AI entrypoint: existing `build_ask_knowledge` → `AskKnowledge.execute` only (no new production ports).
