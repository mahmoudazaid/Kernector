# Spike-owned evaluation assets

Experiment runners, results, dashboards, and architecture decisions stay in
`data/eval/spikes/<id>/` or the matching `docs/spikes/` tree.

Shared datasets, benchmarks, and utilities live beside this directory.
Spikes consume those assets; they do not own a second copy.

See [`../MIGRATION.md`](../MIGRATION.md) for #599, #733, and #734 adoption steps.
