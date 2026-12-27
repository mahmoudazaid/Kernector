# ShopNova v1 (shared)

Shared ShopNova evaluation corpus. See [PROVENANCE.md](PROVENANCE.md).

Consumers: `#599`, `#734`, `#608`, `#733`, `#738`, and future spikes via `data/eval/shared/loaders/dataset.py`.

Each evaluation spike versions its own cases, ground truth, thresholds, and results under `data/eval/spikes/<id>/`. This directory holds only reusable dataset inputs.

Application source identity is recorded separately in
[`../source_snapshots/v1/`](../source_snapshots/v1/README.md). Keep this Jira
corpus SHA-256 unchanged.
