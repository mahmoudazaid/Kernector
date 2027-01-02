# #733 comparative benchmark reports

Canonical dashboard: `comparative_dashboard.html`.

The active t270u owner-review dashboard is `comparative_dashboard.html`. The native-agent supporting report is `native_agent_comparative_dashboard.html`. Superseded snapshots, including `733-t270u-prearchive-20270101T234103Z`, live under `history/previous_runs/`.

## Directory structure

```text
733/
├── README.md
├── comparative_dashboard.html
├── native_agent_comparative_dashboard.html
├── results/
├── analysis/
├── validation/
├── rca/
├── runs/
└── history/
```

The `733/` root contains this README, the canonical comparative dashboard, and the native-agent comparative dashboard. Historical #733 snapshots live under `history/previous_runs/`. Historical #734 reports live under `history/734/`. Verification screenshots live under `history/screenshots/`.

## Report generation

```bash
uv run python data/eval/spikes/734/scripts/generate_733_report.py
```

`generate_733_report.py` is the only writer of the canonical dashboard. Report regeneration is independent of benchmark execution and consumes the latest completed execution artifacts.

## Benchmark execution

```bash
uv run python data/eval/spikes/734/scripts/run_t61u_experiments.py --stage all
```

After every completed t61u summary, the runner regenerates this same dashboard. A report-generation failure fails the runner.

t76u Graphify native-workflow investigation artifacts live under `rca/graphify/t76u_*.json`. Classify with:

```bash
uv run python data/eval/spikes/734/scripts/run_t76u_graphify_validation.py --stage classify
```

Then regenerate this same dashboard. t81u remaining Graphify validation artifacts live under `rca/graphify/t81u_*.json`. Classify with:

```bash
uv run python data/eval/spikes/734/scripts/run_t81u_graphify_validation.py --stage classify
```

t103u DeepSeek OpenRouter rerun artifacts live under `rca/graphify/t103u_*.json`. Score with:

```bash
uv run python data/eval/spikes/734/scripts/run_t103u_deepseek_benchmark.py
uv run python data/eval/spikes/734/scripts/sanitize_733_overlays.py
```

Current Config A/B/C/E/H1/H2 overlays use frozen `deepseek/deepseek-v4.1-flash`. Historical GPT-5-mini results remain under `history/previous_runs/733-gpt5mini-historical-llm/`. Native Graphify DeepSeek-via-OpenRouter is NOT_SUPPORTED. Acceptance remains INCONCLUSIVE until owner hash approval and dual review.

## Data sources

- `results/current_results_manifest.json` — canonical current-run pointer
- `results/benchmark_manifest.json` — configuration and dataset pins
- `results/configuration_comparison.json` — configuration metrics
- `rca/graphify/` and `rca/oasdiff/` — diagnostic experiment scores
- `runs/exploratory/` — measured configuration artifacts
- `data/eval/spikes/734/competitors/` — competitor registries
- `history/previous_runs/` — preserved historical snapshots

## Adding experiments and metrics

Register new configurations, variants, datasets, competitors, or metrics in the existing manifests and RCA artifacts. The generator discovers those registries and updates the canonical 12-tab dashboard. Preserve `comparative_dashboard.html`. The native-agent extension report is `native_agent_comparative_dashboard.html`.

Native-agent execution:

```bash
uv run python data/eval/spikes/734/scripts/run_t193u_native_agent_benchmark.py --stage all
uv run python data/eval/spikes/734/scripts/generate_native_agent_report.py
```

Missing measurements stay N/A. Citation validity is not impact-detection accuracy. Diagnostic scores are not acceptance-grade evidence.
