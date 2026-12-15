# Configuration G — External toolchain without Kernector

**Stack:** Graphify (code/dependency graph MCP) + Claude Code (reasoning agent) + Jira MCP (work items / relationships). Optional **G+oasdiff** variant adds local oasdiff for OpenAPI diffs.

This configuration measures whether customers can get planning-time change impact analysis **without** Kernector retrieval, indexing, reasoning, orchestration, or analysis.

## Fairness rules

| Rule | Enforcement |
| --- | --- |
| No Kernector product seams | `runner.py` and siblings must not import `application` / `composition` / `presentation` / `domain` / `packs` / `infrastructure` (architecture test) |
| Same cases / GT / metrics / safety | Reuse `#734` harness under `data/eval/spikes/734/` |
| No ground-truth leakage | Adapters must not read `ground_truth/` |
| No fabricated results | Stub marks dimensions `unsupported` until a real external session is recorded |
| Document tool gaps | Unsupported MCP (e.g. Xray) → explicit `unsupported` / `blocked` comparative metrics |

## Toolchain (external)

| Component | Role | Access notes |
| --- | --- | --- |
| Graphify hosted MCP (`https://api.graphify.com/mcp`) | Code graph, `graphify_impact`, tests-for, neighbors | Account + indexed repos; OAuth via Claude Code |
| Claude Code | Agent that calls MCP tools and produces findings | Model pin recorded on run pins |
| Jira MCP / Atlassian MCP | Requirements, WIs, links | Workspace credentials; site admin may gate Forge MCP |
| Xray (if available) | Test evidence | Mark `unsupported` when connector unavailable |
| oasdiff (optional G+) | Contract revision diffs | Local CLI; not Kernector contract-change ports |

## Stub behavior (current)

`run_config_g_case` **does not** call external APIs and **does not** invent impacts. It returns a validated prediction with all core dimensions in `unsupported_dimensions` and product gaps naming the missing toolchain execution.

Replace the stub only after:

1. ShopNova (or approved substitute) repos are indexed in Graphify
2. Jira MCP can read the same planning-time WI snapshot used by Config A
3. A pinned Claude Code / model session is recorded with prompt hashes
4. Predictions are written through the shared `#734` prediction contract + citation validation

## Comparative metrics

Populate `contracts.comparative_metrics` rows for Config G vs A–F. Status must be `not_measured` / `blocked` / `unsupported` until real values exist. `measured` requires an explicit `value`.

## Variants

| Variant | Letter | Tools |
| --- | --- | --- |
| External baseline | **G** | Graphify + Claude Code + Jira MCP (+ optional public MCPs) |
| External + oasdiff | **G** run with `variant=oasdiff` in pins notes | G + local oasdiff |

Do not collapse G into Config F (competitor product baselines from `#733`).
