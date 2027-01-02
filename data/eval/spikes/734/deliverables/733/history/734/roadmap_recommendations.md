# Roadmap recommendations (spike outputs only)

Does **not** modify GitHub milestones or production architecture.

## Ranked improvements by business value (conditional on measurement)

1. **Unblock eligible_core** — corpus approval + planning snapshots + dual review + GT freeze (≥30)
2. **Run Config A** on frozen holdout with PROTOCOL CIs — establish baseline vs manual
3. **Run Config G stub→live** — validate cheap external reproduction threat
4. **Integrate oasdiff path (#738)** for API breaking-change dimension rather than rebuilding
5. **Integrate/partner Graphify (#608)** for cross-repo graph; avoid duplicating CAST/Sourcegraph

## Build vs integrate (docs-backed)

See dashboard `build_vs_integrate` and `competitive_differentiation.md`.

## Defer / remove

- Do not prioritize Atlas (F10) DB impact until DB GT approved
- Do not claim BYOK/local-model parity without competitor hands-on + Kernector measurement
