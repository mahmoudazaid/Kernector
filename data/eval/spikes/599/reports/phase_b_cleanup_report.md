# Phase B — Incremental Cleanup Report

## Performed (corpus / docs only)
1. Active `corpus.json` rewritten in place after protected baseline freeze (`590b4e76…`).
2. `domain_glossary.json` replaced with e-commerce/WMS glossary (telecom glossary superseded).
3. Phase B reports written; Phase A audit retained as history.
4. Superseded semantic content inside REPLACE tickets replaced (single active corpus).
5. Rejected / obsolete screenshot files **not deleted** yet (still referenced until Phase D regeneration + ingestion exclusion).
6. Custom DocTypes / seed scripts / Playwright **not deleted** yet (Phase C after native trial validation).

## Deferred cleanup (Phase C/D after approval)
| Artifact | Action when approved |
|---|---|
| SN Inventory Reservation DocType | Remove after native SRE validation |
| SN Fulfillment Equipment / Channel / Config Wizard | Remove after warehouse/fulfillment redesign implemented |
| `data/eval/spikes/599/attachments/**` rejected PNGs | Exclude from ingestion; replace in Phase D |
| Telecom seed/scenario fixtures in shopnova-erp | Replace then delete |
| Obsolete manifests referencing telecom metrics | Update when screenshots regenerate |

## Preserved
- Active corpus (single) — SHA `25eca4e49e862c48dc04a70aaab964830757e53fcedd2e44999c4f7147bce975`
- Protected baseline SHA `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`
- Phase A audit history
- Unrelated repository changes / Kernector production code (untouched)
