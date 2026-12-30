# Graphify evaluation spike (#608)

Supplier/adapter evaluation for Graphify as a candidate `#731` code-usage evidence backend. Feeds `#734` Config **B/C readiness** only — does **not** declare `#734` product GO/NO-GO.

| Role | Location |
| --- | --- |
| Protocol | [PROTOCOL.md](PROTOCOL.md) |
| Deliverables | [deliverables/](deliverables/) |
| #734 handoff | [deliverables/handoff_734/](deliverables/handoff_734/) |
| PoC / CLI wrappers | [poc/](poc/) |
| Harness | `data/eval/spikes/608/` |
| Tests | `test/spikes/608_graphify_evaluation/` |
| Proposed ADR | `docs/adr/0022-code-usage-evidence-port.md` (re-check free number) |

## Status

| Gate | Status |
| --- | --- |
| Plan approved | Yes |
| Manifest freeze | **draft** — 8 eligible cases left; must be re-sampled and re-frozen (`data/eval/spikes/608/cases/manifest.json`) |
| Seven checks | **filled** — CLI measured; hosted unverified (`deliverables/seven_checks.json`) |
| Recall baselines | **invalidated** — tip-clone / harness issues; remeasure after freeze (`deliverables/recall_report.json`) |
| #608 decision (#731 only) | **INCONCLUSIVE** for Graphify-as-default (`deliverables/decision.md`) |
| #734 Config B/C readiness | Exported under `deliverables/handoff_734/` — **not** product GO/NO-GO |
| Proposed ADR | `docs/adr/0022-code-usage-evidence-port.md` |

## Verify

```bash
uv run pytest test/spikes/608_graphify_evaluation/ -q
```

Live Graphify/Sourcegraph runs are recorded under `data/eval/spikes/608/runs/` and are not fabricated in CI.
