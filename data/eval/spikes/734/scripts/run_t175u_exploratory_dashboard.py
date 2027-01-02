#!/usr/bin/env python3
"""t175u exploratory #733 dashboard from reused t170u retrieval outputs.

Evaluation-only. Recalculates Precision@K / Recall@K / F1@K on identical
ranked-file budgets. Does not rebuild Graphify indexes, modify Ground Truth,
overwrite historical artifacts, freeze labels, or change production mappers.
"""

from __future__ import annotations

import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
EVAL_ROOT = REPO / "data" / "eval"
for _path in (str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO), str(EVAL_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from poc.oasdiff_eval_scoring import evaluation_classification  # noqa: E402
from shared.scoring.code_dependency_methodology import score_set_overlap  # noqa: E402
from shared.validation.packages import load_json  # noqa: E402

from run_t170u_exploratory_comparison import (  # noqa: E402
    normalize_source_path,
    prospective_dependency_gold,
    prospective_possible_files,
    prospective_retrieval_gold,
)

T170U = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t170u"
OUT = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t175u"
CODE_PKG = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2"
API_PKG = EVAL_ROOT / "benchmarks" / "api_contract" / "v2"
DOWNSTREAM_PKG = EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "v2"
GRAPHS = {
    "shopnova": SPIKE_EVAL
    / ".run"
    / "graphify"
    / "shopnova_snapshot_v1_codeonly"
    / "graphify-out"
    / "graph.json",
    "erpnext": SPIKE_EVAL
    / ".run"
    / "graphify"
    / "t170u_erpnext_snapshot_codeonly"
    / "graphify-out"
    / "graph.json",
    "frappe": SPIKE_EVAL
    / ".run"
    / "graphify"
    / "t170u_frappe_pin_codeonly"
    / "graphify-out"
    / "graph.json",
}
K_VALUES = (5, 10, 24)
UNSCORED_VALIDATION_NEGATIVE = "openai-a9b863bd-8fc7f83b"
HISTORICAL_VALID_PAIR = "openai-8fc7f83b-45a7d3cc"
SYSTEMS = (
    ("lexical_file_retrieval", "kernector_rag", "Lexical file retrieval (t170u baseline)"),
    ("integrated_graphify_g7", "integrated_graphify", "Integrated Graphify G7"),
    ("graphify_primary", "native_graphify", "Graphify-primary (G1 reuse)"),
    ("native_graphify_cli", "native_graphify", "Native Graphify CLI G1"),
)
BLOCKED = {
    "kernector_hybrid_rag": {
        "status": "BLOCKED",
        "reason": (
            "Actual Kernector hybrid RAG is unavailable for this snapshot-bound "
            "run. No ShopNova/ERPNext/Frappe snapshot hybrid index exists; the "
            "live workspace catalog holds unrelated GitHub/Jira documents; "
            "embedding API credentials are absent; prospective cases have no "
            "reconstructable planning-time ticket snapshots. Lexical t170u "
            "retrieval is reported separately and is not hybrid RAG."
        ),
    },
    "kernector_rag_plus_integrated_graphify": {
        "status": "BLOCKED",
        "reason": (
            "Kernector RAG + integrated Graphify requires actual hybrid RAG. "
            "Hybrid RAG is blocked, so this configuration was not executed. "
            "Integrated Graphify G7 retrieval is reported as G7, not as RAG+Graphify."
        ),
    },
    "native_graphify_mcp": {
        "status": "BLOCKED",
        "reason": (
            "Native Graphify MCP is unavailable: no authorized recorded "
            "Graphify MCP + Claude + Jira session, and the jira CLI is absent. "
            "Native Graphify CLI G1 is reported instead of simulating MCP."
        ),
    },
    "claim_citation_grounding": {
        "status": "BLOCKED",
        "reason": (
            "Claim-level citation grounding requires the Config A assemble/ask "
            "pipeline and reconstructable planning snapshots. Retrieval-evidence "
            "path coverage against source_evidence is reported separately."
        ),
    },
}


def _now() -> str:
    """Return an RFC 3339 UTC timestamp.

    Returns:
        str: Timestamp ending in ``Z``.
    """
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _mean(values: Iterable[float | None]) -> float | None:
    """Return the arithmetic mean of finite values.

    Args:
        values (Iterable[float | None]): Candidate numbers.

    Returns:
        float | None: Mean, or ``None`` when no finite values exist.
    """
    nums = [float(item) for item in values if item is not None]
    if not nums:
        return None
    return sum(nums) / len(nums)


def score_ranked_at_k(
    retrieved: Iterable[str] | None,
    gold: Iterable[str] | None,
    *,
    k: int,
    possible: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Score ranked retrieval at a file budget of ``k``.

    Precision uses ``|retrieved[:k]|`` as the denominator so shorter ranked
    lists are not silently padded. Empty gold stays unscored.

    Args:
        retrieved (Iterable[str] | None): Rank-ordered retrieved files.
        gold (Iterable[str] | None): Retrieval gold files.
        k (int): Ranked-file budget.
        possible (Iterable[str] | None): Optional files neither required nor
            penalized. Keyword-only. Defaults to ``None``.

    Returns:
        dict[str, Any]: Counts and Precision/Recall/F1 at ``k``.
    """
    ranked = [str(path) for path in (retrieved or []) if str(path)][:k]
    gold_list = [str(path) for path in (gold or []) if str(path)]
    if not gold_list:
        return {
            "scored": False,
            "reason": "empty_gold",
            "k": k,
            "retrieved_at_k": ranked,
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "precision": None,
            "recall": None,
            "f1": None,
        }
    overlap = score_set_overlap(ranked, gold_list, possible=possible)
    if not overlap.get("scored"):
        return {
            "scored": False,
            "reason": str(overlap.get("reason") or "unscored"),
            "k": k,
            "retrieved_at_k": ranked,
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "precision": None,
            "recall": None,
            "f1": None,
        }
    tp = int(overlap["true_positive"])
    fp = int(overlap["false_positive"])
    fn = int(overlap["false_negative"])
    denom = len(ranked)
    precision = (tp / denom) if denom else 0.0
    recall = (tp / (tp + fn)) if (tp + fn) else None
    f1 = None
    if recall is not None and (precision + recall):
        f1 = 2 * precision * recall / (precision + recall)
    elif recall is not None:
        f1 = 0.0
    return {
        "scored": True,
        "reason": "ok",
        "k": k,
        "retrieved_at_k": ranked,
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "possible_matched": overlap.get("possible_matched") or [],
    }


def _split_for(case_id: str, cases: Mapping[str, Any]) -> str:
    """Return the prospective split for a case identifier.

    Args:
        case_id (str): Prospective case identifier.
        cases (Mapping[str, Any]): Loaded cases package.

    Returns:
        str: ``tuning`` or ``held_out``.
    """
    for row in cases.get("cases") or []:
        if str(row.get("case_id") or "") == case_id:
            return str(row.get("split") or "tuning")
    return "tuning"


def _normalize_graph_file(path: str, repo: str) -> str:
    """Normalize a Graphify source_file onto Ground Truth package paths.

    Args:
        path (str): Graph ``source_file`` value.
        repo (str): Graph repository key.

    Returns:
        str: Package-relative path.
    """
    return normalize_source_path(path, repo=repo)


def load_file_pair_index() -> dict[str, set[tuple[str, str]]]:
    """Load snapshot-bound Graphify file-to-file edges.

    Args:
        None.

    Returns:
        dict[str, set[tuple[str, str]]]: Directed file pairs keyed by repo.
    """
    index: dict[str, set[tuple[str, str]]] = {}
    for repo, path in GRAPHS.items():
        payload = json.loads(path.read_text(encoding="utf-8"))
        nodes = {
            str(node.get("id") or ""): _normalize_graph_file(
                str(node.get("source_file") or ""), repo
            )
            for node in payload.get("nodes") or []
            if isinstance(node, Mapping)
        }
        edges = payload.get("links") or payload.get("edges") or []
        pairs: set[tuple[str, str]] = set()
        for edge in edges:
            if not isinstance(edge, Mapping):
                continue
            source = nodes.get(str(edge.get("source") or ""), "")
            target = nodes.get(str(edge.get("target") or ""), "")
            if source and target and source != target:
                pairs.add((source, target))
        index[repo] = pairs
    return index


def gold_file_pairs(case: Mapping[str, object]) -> list[str]:
    """Return dependency gold as ``source->target`` file pairs.

    Graphify relation kinds do not match prospective Ground Truth kinds, so
    dependency accuracy is scored on file pairs rather than exact triples.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.

    Returns:
        list[str]: Canonical file-pair identifiers.
    """
    pairs: list[str] = []
    seen: set[str] = set()
    for edge in case.get("expected_dependencies") or []:
        if not isinstance(edge, Mapping):
            continue
        source = str(edge.get("source") or edge.get("source_file") or "")
        target = str(edge.get("target") or edge.get("target_file") or "")
        if not source or not target:
            continue
        key = f"{source}->{target}"
        if key in seen:
            continue
        seen.add(key)
        pairs.append(key)
    return pairs


def predicted_file_pairs(
    retrieved: Iterable[str],
    graph_index: Mapping[str, set[tuple[str, str]]],
) -> list[str]:
    """Return snapshot-graph file pairs among retrieved files.

    Args:
        retrieved (Iterable[str]): Retrieved files at the scored budget.
        graph_index (Mapping[str, set[tuple[str, str]]]): Repo file-pair index.

    Returns:
        list[str]: Predicted ``source->target`` identifiers.
    """
    retrieved_set = set(retrieved)
    predicted: list[str] = []
    seen: set[str] = set()
    for repo, pairs in graph_index.items():
        del repo
        for source, target in pairs:
            if source in retrieved_set and target in retrieved_set:
                key = f"{source}->{target}"
                if key not in seen:
                    seen.add(key)
                    predicted.append(key)
    return predicted


def _mean_prf(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-case Precision/Recall/F1 rows.

    Args:
        rows (list[dict[str, Any]]): Scored case metric rows.

    Returns:
        dict[str, Any]: Mean metrics and confusion totals.
    """
    scored = [row for row in rows if row.get("scored")]
    return {
        "n_cases": len(rows),
        "n_scored": len(scored),
        "n_unscored": len(rows) - len(scored),
        "mean_precision": _mean(row.get("precision") for row in scored),
        "mean_recall": _mean(row.get("recall") for row in scored),
        "mean_f1": _mean(row.get("f1") for row in scored),
        "true_positive": sum(int(row.get("true_positive") or 0) for row in scored),
        "false_positive": sum(int(row.get("false_positive") or 0) for row in scored),
        "false_negative": sum(int(row.get("false_negative") or 0) for row in scored),
    }


def _confusion(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    """Score binary breaking predictions, keeping unknowns separate.

    Args:
        rows (list[dict[str, Any]]): Pair result rows.
        key (str): Prediction field name.

    Returns:
        dict[str, Any]: Confusion counts, coverage, and unknowns.
    """
    tp = fp = fn = tn = unknown = 0
    scored = 0
    for row in rows:
        if not row.get("scored"):
            continue
        scored += 1
        expected = row.get("expected_breaking")
        predicted = row.get(key)
        if predicted is None or expected is None:
            unknown += 1
            continue
        if expected is True and predicted is True:
            tp += 1
        elif expected is False and predicted is True:
            fp += 1
        elif expected is True and predicted is False:
            fn += 1
        elif expected is False and predicted is False:
            tn += 1
    classified = tp + fp + fn + tn
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = None
    if precision is not None and recall is not None:
        f1 = 0.0 if (precision + recall) == 0 else 2 * precision * recall / (precision + recall)
    return {
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "true_negative": tn,
        "unknown": unknown,
        "classified": classified,
        "scored": scored,
        "coverage": (classified / scored) if scored else None,
        "accuracy": (tp + tn) / classified if classified else None,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _load_spec(rel: str) -> dict[str, Any]:
    """Load a stored OpenAPI YAML document.

    Args:
        rel (str): Path relative to ``data/eval``.

    Returns:
        dict[str, Any]: Parsed specification mapping.
    """
    payload = yaml.safe_load((EVAL_ROOT / rel).read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def score_code_retrieval(graph_index: Mapping[str, set[tuple[str, str]]]) -> dict[str, Any]:
    """Recalculate K-budget retrieval, dependency, and evidence metrics.

    Args:
        graph_index (Mapping[str, set[tuple[str, str]]]): Snapshot graph pairs.

    Returns:
        dict[str, Any]: System metrics, case rows, and blocked configurations.
    """
    retrieval = load_json(T170U / "code_retrieval.json")
    cases_doc = load_json(CODE_PKG / "cases.json")
    gold_doc = load_json(CODE_PKG / "ground_truth.json")
    gold_by_id = {
        str(row.get("case_id") or ""): row for row in gold_doc.get("cases") or []
    }
    t170u_systems = retrieval.get("systems") or {}
    system_rows: dict[str, list[dict[str, Any]]] = {}
    for system_id, t170u_key, _label in SYSTEMS:
        cases_out: list[dict[str, Any]] = []
        for case in t170u_systems.get(t170u_key, {}).get("cases") or []:
            case_id = str(case.get("case_id") or "")
            gold = gold_by_id.get(case_id) or {}
            retrieved = [str(path) for path in case.get("retrieved_files") or []]
            retrieval_gold = prospective_retrieval_gold(gold)
            possible = prospective_possible_files(gold)
            at_k = {
                str(k): score_ranked_at_k(
                    retrieved, retrieval_gold, k=k, possible=possible
                )
                for k in K_VALUES
            }
            evidence_gold = [
                str(item.get("path") or "")
                for item in gold.get("source_evidence") or []
                if isinstance(item, Mapping) and item.get("path")
            ]
            evidence = score_ranked_at_k(retrieved, evidence_gold, k=24)
            dep_gold = gold_file_pairs(gold)
            kind_gold = prospective_dependency_gold(gold)
            retrieved_24 = retrieved[:24]
            dep_pred = predicted_file_pairs(retrieved_24, graph_index)
            if not dep_gold:
                dep_score = {
                    "scored": False,
                    "reason": "empty_gold",
                    "predicted": dep_pred,
                }
            else:
                overlap = score_set_overlap(dep_pred, dep_gold)
                tp = int(overlap["true_positive"])
                fp = int(overlap["false_positive"])
                fn = int(overlap["false_negative"])
                precision = tp / (tp + fp) if tp + fp else 0.0
                recall = tp / (tp + fn) if tp + fn else None
                f1 = None
                if recall is not None and (precision + recall):
                    f1 = 2 * precision * recall / (precision + recall)
                elif recall is not None:
                    f1 = 0.0
                dep_score = {
                    "scored": True,
                    "reason": "file_pair",
                    "true_positive": tp,
                    "false_positive": fp,
                    "false_negative": fn,
                    "precision": precision,
                    "recall": recall,
                    "f1": f1,
                    "predicted": dep_pred,
                    "gold_kind_triples": kind_gold,
                }
            cases_out.append(
                {
                    "case_id": case_id,
                    "split": _split_for(case_id, cases_doc),
                    "query": str(case.get("query") or ""),
                    "elapsed_ms": case.get("elapsed_ms"),
                    "retrieved_count": len(retrieved),
                    "retrieved_files": retrieved,
                    "at_k": at_k,
                    "dependency_file_pairs": dep_score,
                    "retrieval_evidence_grounding": evidence,
                }
            )
        system_rows[system_id] = cases_out

    metrics: dict[str, Any] = {}
    for system_id, _key, label in SYSTEMS:
        rows = system_rows[system_id]
        by_split: dict[str, Any] = {}
        for split in ("tuning", "held_out"):
            split_rows = [row for row in rows if row["split"] == split]
            by_split[split] = {
                "at_k": {
                    str(k): _mean_prf([row["at_k"][str(k)] for row in split_rows])
                    for k in K_VALUES
                },
                "dependency_file_pairs": _mean_prf(
                    [row["dependency_file_pairs"] for row in split_rows]
                ),
                "retrieval_evidence_grounding": _mean_prf(
                    [row["retrieval_evidence_grounding"] for row in split_rows]
                ),
                "latency_ms_mean": _mean(row.get("elapsed_ms") for row in split_rows),
                "retrieved_count_mean": _mean(
                    float(row.get("retrieved_count") or 0) for row in split_rows
                ),
            }
        metrics[system_id] = {"label": label, "splits": by_split}

    lexical = metrics["lexical_file_retrieval"]["splits"]
    incremental = {}
    for system_id in ("integrated_graphify_g7", "graphify_primary", "native_graphify_cli"):
        incremental[system_id] = {}
        for split in ("tuning", "held_out"):
            incremental[system_id][split] = {}
            for k in K_VALUES:
                base = lexical[split]["at_k"][str(k)]["mean_recall"]
                other = metrics[system_id]["splits"][split]["at_k"][str(k)]["mean_recall"]
                incremental[system_id][split][str(k)] = (
                    None if base is None or other is None else other - base
                )
    return {
        "query_source": "benchmarks/code_dependencies/v2/cases.json",
        "retrieval_source": "runs/exploratory/t170u/code_retrieval.json",
        "graphs": {
            "shopnova": "shopnova_snapshot_v1_codeonly",
            "erpnext": "t170u_erpnext_snapshot_codeonly",
            "frappe": "t170u_frappe_pin_codeonly",
        },
        "k_values": list(K_VALUES),
        "identical_ranked_file_budgets": True,
        "systems": metrics,
        "cases": system_rows,
        "blocked": BLOCKED,
        "incremental_recall_vs_lexical": incremental,
        "notes": {
            "hybrid_rag": BLOCKED["kernector_hybrid_rag"]["reason"],
            "lexical_is_not_hybrid": True,
            "graphify_primary_equals_native_cli": (
                "Graphify-primary and Native Graphify CLI reuse the same t170u "
                "G1 ranked files. Native Graphify MCP remains blocked."
            ),
            "dependency_scoring": (
                "Dependency accuracy uses file pairs from reused snapshot graphs "
                "among the ranked files at K=24. Prospective kinds are retained "
                "as audit metadata and are not required to match Graphify relations."
            ),
            "citation": BLOCKED["claim_citation_grounding"]["reason"],
        },
    }


def score_contracts() -> dict[str, Any]:
    """Compare native oasdiff, ADR 0021 mapping, and proposed eval mapping.

    Returns:
        dict[str, Any]: Pair rows and split metrics. Downstream stays UNKNOWN.
    """
    stored = load_json(T170U / "contract_classification.json")
    cases_doc = load_json(API_PKG / "cases.json")
    gold_doc = load_json(API_PKG / "ground_truth.json")
    gold_by_id: dict[str, Any] = {}
    for group in ("controlled_pairs", "historical_pairs", "pairs"):
        value = gold_doc.get(group)
        rows = value if isinstance(value, list) else (
            value.get("pairs") if isinstance(value, Mapping) else []
        )
        for row in rows or []:
            if isinstance(row, Mapping) and row.get("case_id"):
                gold_by_id[str(row.get("case_id") or "")] = row
    spec_by_id = {}
    for group in ("controlled_pairs", "historical_pairs"):
        for row in cases_doc.get(group) or []:
            spec_by_id[str(row.get("case_id") or "")] = row

    pair_rows: list[dict[str, Any]] = []
    for row in stored.get("pairs") or []:
        case_id = str(row.get("case_id") or "")
        spec = spec_by_id.get(case_id) or {}
        gold = gold_by_id.get(case_id) or {}
        proposed = None
        proposed_class = None
        docs_only = False
        if case_id != UNSCORED_VALIDATION_NEGATIVE and spec.get("baseline_spec") and spec.get(
            "candidate_spec"
        ):
            classified = evaluation_classification(
                change_ids=[str(item) for item in row.get("native_finding_ids") or []],
                baseline=_load_spec(str(spec.get("baseline_spec"))),
                candidate=_load_spec(str(spec.get("candidate_spec"))),
            )
            proposed = classified.get("predicted_breaking")
            proposed_class = classified.get("classification")
            docs_only = bool(classified.get("docs_only"))
        scored = bool(row.get("scored"))
        pair_rows.append(
            {
                "case_id": case_id,
                "revision_kind": row.get("revision_kind"),
                "scored": scored,
                "expected_breaking": gold.get("expected_breaking")
                if scored
                else None,
                "native_finding_ids": row.get("native_finding_ids") or [],
                "native_predicted_breaking": row.get("native_predicted_breaking"),
                "current_mapping_classification": row.get("kernector_classification"),
                "current_mapping_predicted_breaking": row.get(
                    "kernector_predicted_breaking"
                ),
                "proposed_mapping_classification": proposed_class,
                "proposed_mapping_predicted_breaking": proposed,
                "docs_only": docs_only,
                "downstream_impact": "UNKNOWN",
                "reason": row.get("reason"),
            }
        )

    controlled = [row for row in pair_rows if row.get("revision_kind") == "controlled_revision_pair"]
    historical_valid = [
        row
        for row in pair_rows
        if row.get("case_id") == HISTORICAL_VALID_PAIR
    ]
    downstream = load_json(DOWNSTREAM_PKG / "cases.json")
    return {
        "engine_findings_source": "runs/exploratory/t170u/contract_classification.json",
        "current_mapping": "ADR 0021 classify_oasdiff_result (unchanged)",
        "proposed_mapping": (
            "Evaluation-only eval.compat.v2: deprecated path removal is breaking; "
            "documentation-only structural diffs are non-breaking. Production "
            "classify.py is unchanged pending ADR 0021 amendment approval."
        ),
        "adr_0021_conflict": (
            "Accepted ADR 0021 D8 maps ERR as breaking, WARN without ERR as "
            "unknown, INFO-only with matching opaque surfaces as non_breaking, "
            "and empty [] with differing fingerprints as unknown. Changing "
            "production classify.py to follow eval.compat.v2 would contradict "
            "that Accepted decision, so the proposed mapping is evaluation-only."
        ),
        "pairs": pair_rows,
        "controlled": {
            "native_oasdiff": _confusion(controlled, "native_predicted_breaking"),
            "current_mapping": _confusion(
                controlled, "current_mapping_predicted_breaking"
            ),
            "proposed_mapping": _confusion(
                controlled, "proposed_mapping_predicted_breaking"
            ),
        },
        "historical_valid": {
            "native_oasdiff": _confusion(
                historical_valid, "native_predicted_breaking"
            ),
            "current_mapping": _confusion(
                historical_valid, "current_mapping_predicted_breaking"
            ),
            "proposed_mapping": _confusion(
                historical_valid, "proposed_mapping_predicted_breaking"
            ),
        },
        "validation_negative": {
            "case_id": UNSCORED_VALIDATION_NEGATIVE,
            "scored": False,
            "reason": "validation_negative",
        },
        "downstream_impact": {
            "case_count": len(downstream.get("cases") or []),
            "status": "UNKNOWN",
            "scored": False,
            "note": (
                "Consumer evidence is missing. Downstream impact stays UNKNOWN "
                "and is not treated as NOT_APPLICABLE."
            ),
        },
    }


def _fmt(value: Any, digits: int = 3) -> str:
    """Format a metric for HTML tables.

    Args:
        value (Any): Metric value.
        digits (int): Decimal places.

    Returns:
        str: Display string.
    """
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return html.escape(str(value))


def _svg_grouped_bars(
    title: str,
    groups: list[str],
    series: list[tuple[str, list[float | None], str]],
) -> str:
    """Render a grouped bar chart as inline SVG.

    Args:
        title (str): Chart title.
        groups (list[str]): Category labels.
        series (list[tuple[str, list[float | None], str]]): Name, values, color.

    Returns:
        str: SVG markup.
    """
    width = 760
    height = 280
    left = 48
    bottom = 48
    top = 28
    plot_w = width - left - 16
    plot_h = height - top - bottom
    n_groups = max(len(groups), 1)
    n_series = max(len(series), 1)
    group_w = plot_w / n_groups
    bar_w = group_w / (n_series + 1)
    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">',
        f'<text x="{left}" y="18" class="chart-title">{html.escape(title)}</text>',
        f'<line x1="{left}" y1="{top + plot_h}" x2="{left + plot_w}" y2="{top + plot_h}" class="axis"/>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}" class="axis"/>',
    ]
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = top + plot_h - tick * plot_h
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}" class="grid"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" class="tick" text-anchor="end">{tick:.2f}</text>'
        )
    for g_index, group in enumerate(groups):
        gx = left + g_index * group_w
        parts.append(
            f'<text x="{gx + group_w / 2:.1f}" y="{height - 16}" class="tick" text-anchor="middle">{html.escape(group)}</text>'
        )
        for s_index, (_name, values, color) in enumerate(series):
            raw = values[g_index] if g_index < len(values) else None
            value = 0.0 if raw is None else max(0.0, min(1.0, float(raw)))
            x = gx + (s_index + 0.4) * bar_w
            bar_h = value * plot_h
            y = top + plot_h - bar_h
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w * 0.85:.1f}" height="{bar_h:.1f}" fill="{color}"/>'
            )
    legend_x = left
    for s_index, (name, _values, color) in enumerate(series):
        lx = legend_x + s_index * 180
        parts.append(f'<rect x="{lx}" y="{height - 8}" width="10" height="10" fill="{color}"/>')
        parts.append(
            f'<text x="{lx + 14}" y="{height - 0}" class="tick">{html.escape(name)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def render_dashboard(payload: Mapping[str, Any]) -> str:
    """Render the standalone exploratory dashboard HTML.

    Args:
        payload (Mapping[str, Any]): Computed t175u report payload.

    Returns:
        str: HTML document.
    """
    code = payload["code"]
    contracts = payload["contracts"]
    lexical = code["systems"]["lexical_file_retrieval"]["splits"]["held_out"]
    g7 = code["systems"]["integrated_graphify_g7"]["splits"]["held_out"]
    g1 = code["systems"]["graphify_primary"]["splits"]["held_out"]
    rec_lexical = lexical["at_k"]["24"]["mean_recall"]
    rec_g7 = g7["at_k"]["24"]["mean_recall"]
    rec_g1 = g1["at_k"]["24"]["mean_recall"]
    proposed = contracts["controlled"]["proposed_mapping"]
    current = contracts["controlled"]["current_mapping"]
    native = contracts["controlled"]["native_oasdiff"]

    graphify_chart = _svg_grouped_bars(
        "Held-out mean Recall@K",
        ["K=5", "K=10", "K=24"],
        [
            (
                "Lexical",
                [lexical["at_k"][str(k)]["mean_recall"] for k in K_VALUES],
                "#c45c26",
            ),
            (
                "Graphify G7",
                [g7["at_k"][str(k)]["mean_recall"] for k in K_VALUES],
                "#1f6f6a",
            ),
            (
                "Graphify-primary / CLI",
                [g1["at_k"][str(k)]["mean_recall"] for k in K_VALUES],
                "#3d4f7c",
            ),
        ],
    )
    precision_chart = _svg_grouped_bars(
        "Held-out mean Precision@K",
        ["K=5", "K=10", "K=24"],
        [
            (
                "Lexical",
                [lexical["at_k"][str(k)]["mean_precision"] for k in K_VALUES],
                "#c45c26",
            ),
            (
                "Graphify G7",
                [g7["at_k"][str(k)]["mean_precision"] for k in K_VALUES],
                "#1f6f6a",
            ),
            (
                "Graphify-primary / CLI",
                [g1["at_k"][str(k)]["mean_precision"] for k in K_VALUES],
                "#3d4f7c",
            ),
        ],
    )
    oasdiff_chart = _svg_grouped_bars(
        "Controlled-pair accuracy (classified only)",
        ["Native", "ADR 0021", "Proposed"],
        [
            (
                "Accuracy",
                [native["accuracy"], current["accuracy"], proposed["accuracy"]],
                "#1f6f6a",
            ),
            (
                "Coverage",
                [native["coverage"], current["coverage"], proposed["coverage"]],
                "#c45c26",
            ),
        ],
    )

    def metric_table(system_id: str, split: str) -> str:
        block = code["systems"][system_id]["splits"][split]
        rows = []
        for k in K_VALUES:
            item = block["at_k"][str(k)]
            rows.append(
                "<tr>"
                f"<td>@{k}</td>"
                f"<td>{_fmt(item['mean_precision'])}</td>"
                f"<td>{_fmt(item['mean_recall'])}</td>"
                f"<td>{_fmt(item['mean_f1'])}</td>"
                f"<td>{_fmt(item['false_positive'])}</td>"
                f"<td>{_fmt(item['n_scored'])}</td>"
                "</tr>"
            )
        return (
            "<table><thead><tr><th>K</th><th>P</th><th>R</th><th>F1</th>"
            "<th>FP</th><th>scored</th></tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table>"
        )

    graphify_sections = []
    for system_id, _key, label in SYSTEMS:
        graphify_sections.append(f"<h3>{html.escape(label)}</h3>")
        graphify_sections.append("<div class='split-grid'>")
        for split, title in (("tuning", "Tuning"), ("held_out", "Held-out")):
            block = code["systems"][system_id]["splits"][split]
            graphify_sections.append("<section>")
            graphify_sections.append(f"<h4>{title}</h4>")
            graphify_sections.append(metric_table(system_id, split))
            graphify_sections.append(
                "<p class='meta'>Latency mean "
                f"{_fmt(block['latency_ms_mean'], 1)} ms · retrieved files mean "
                f"{_fmt(block['retrieved_count_mean'], 1)} · dependency F1 "
                f"{_fmt(block['dependency_file_pairs']['mean_f1'])} · evidence "
                f"grounding recall {_fmt(block['retrieval_evidence_grounding']['mean_recall'])}</p>"
            )
            graphify_sections.append("</section>")
        graphify_sections.append("</div>")

    blocked_html = "".join(
        "<article class='blocked'>"
        f"<strong>{html.escape(key)}</strong>"
        f"<p>{html.escape(item['reason'])}</p>"
        "</article>"
        for key, item in code["blocked"].items()
    )

    pair_rows = []
    for row in contracts["pairs"]:
        pair_rows.append(
            "<tr>"
            f"<td>{html.escape(row['case_id'])}</td>"
            f"<td>{_fmt(row['expected_breaking'])}</td>"
            f"<td>{_fmt(row['native_predicted_breaking'])}</td>"
            f"<td>{html.escape(str(row.get('current_mapping_classification') or '—'))}</td>"
            f"<td>{html.escape(str(row.get('proposed_mapping_classification') or '—'))}</td>"
            f"<td>{html.escape(', '.join(row.get('native_finding_ids') or []) or '[]')}</td>"
            f"<td>{html.escape(row['downstream_impact'])}</td>"
            "</tr>"
        )

    case_blocks = []
    lexical_cases = {row["case_id"]: row for row in code["cases"]["lexical_file_retrieval"]}
    g7_cases = {row["case_id"]: row for row in code["cases"]["integrated_graphify_g7"]}
    g1_cases = {row["case_id"]: row for row in code["cases"]["graphify_primary"]}
    for case_id in sorted(lexical_cases):
        lex = lexical_cases[case_id]
        g7c = g7_cases[case_id]
        g1c = g1_cases[case_id]
        case_blocks.append(
            "<details>"
            f"<summary>{html.escape(case_id)} · {html.escape(lex['split'])}</summary>"
            f"<p>{html.escape(lex['query'])}</p>"
            "<table><thead><tr><th>System</th><th>R@5</th><th>R@10</th><th>R@24</th>"
            "<th>FP@24</th><th>Dep F1</th><th>Evidence R@24</th></tr></thead><tbody>"
            + "".join(
                "<tr>"
                f"<td>{html.escape(label)}</td>"
                f"<td>{_fmt(src['at_k']['5']['recall'])}</td>"
                f"<td>{_fmt(src['at_k']['10']['recall'])}</td>"
                f"<td>{_fmt(src['at_k']['24']['recall'])}</td>"
                f"<td>{_fmt(src['at_k']['24']['false_positive'])}</td>"
                f"<td>{_fmt(src['dependency_file_pairs'].get('f1'))}</td>"
                f"<td>{_fmt(src['retrieval_evidence_grounding'].get('recall'))}</td>"
                "</tr>"
                for label, src in (
                    ("Lexical", lex),
                    ("G7", g7c),
                    ("G1 / CLI", g1c),
                )
            )
            + "</tbody></table>"
            f"<p class='meta'>Lexical top files: {html.escape(', '.join(lex['retrieved_files'][:8]))}</p>"
            "</details>"
        )

    recs = [
        (
            "DEFER",
            "Kernector hybrid RAG",
            "Do not treat lexical retrieval as actual hybrid RAG. Hybrid comparison remains blocked until snapshot indexes, credentials, and planning snapshots exist.",
        ),
        (
            "IMPROVE",
            "Integrated Graphify G7",
            "G7 stays inside the 24-file budget. Held-out Recall@24 is compared with lexical on the same cases; adopt only after hybrid RAG can run.",
        ),
        (
            "DEFER",
            "Graphify-primary / native CLI",
            "G1 retrieval is unbounded in the reused t170u outputs. After truncation to K=24 it can be compared, but Graphify-primary without RAG fallback is not an adoption candidate on this evidence.",
        ),
        (
            "REJECT",
            "Native Graphify MCP",
            "MCP was not available. Simulated MCP results were not invented.",
        ),
        (
            "IMPROVE",
            "oasdiff proposed mapping",
            "eval.compat.v2 corrects deprecated path removal and documentation-only classification. Production ADR 0021 mapping stays unchanged until owner approval.",
        ),
        (
            "DEFER",
            "Downstream API impact",
            "All downstream rows remain UNKNOWN because consumer evidence is missing.",
        ),
    ]
    rec_html = "".join(
        f"<tr><td><span class='tag {html.escape(tag.lower())}'>{html.escape(tag)}</span></td>"
        f"<td>{html.escape(name)}</td><td>{html.escape(text)}</td></tr>"
        for tag, name, text in recs
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>t175u EXPLORATORY #733 comparative dashboard</title>
<style>
:root {{
  --ink: #1b1914;
  --paper: #f3efe4;
  --rule: #c9c0ad;
  --accent: #1f6f6a;
  --warn: #c45c26;
  --navy: #3d4f7c;
  --blocked: #6b2d3c;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font: 16px/1.45 "Iowan Old Style", "Palatino Linotype", Palatino, serif;
}}
header {{
  padding: 28px 32px 18px;
  border-bottom: 2px solid var(--ink);
}}
.banner {{
  display: inline-block;
  letter-spacing: 0.14em;
  font: 12px/1 "Avenir Next", "Segoe UI", sans-serif;
  text-transform: uppercase;
  background: var(--warn);
  color: #fff;
  padding: 6px 10px;
}}
h1 {{ margin: 12px 0 6px; font-size: 32px; font-weight: 600; }}
.sub {{ margin: 0; max-width: 70ch; }}
nav {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 32px;
  border-bottom: 1px solid var(--rule);
  position: sticky;
  top: 0;
  background: var(--paper);
}}
nav button {{
  font: 13px/1 "Avenir Next", "Segoe UI", sans-serif;
  border: 1px solid var(--ink);
  background: transparent;
  padding: 8px 10px;
  cursor: pointer;
}}
nav button[aria-selected="true"] {{ background: var(--ink); color: var(--paper); }}
main {{ padding: 24px 32px 64px; }}
.tab {{ display: none; }}
.tab.active {{ display: block; }}
h2 {{ font-size: 24px; margin-top: 0; }}
h3 {{ margin-bottom: 8px; }}
table {{ width: 100%; border-collapse: collapse; margin: 12px 0 20px; font: 13px/1.35 "Avenir Next", "Segoe UI", sans-serif; }}
th, td {{ border-bottom: 1px solid var(--rule); text-align: left; padding: 6px 8px; vertical-align: top; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
.card {{ border: 1px solid var(--ink); padding: 12px; }}
.card strong {{ display: block; font: 22px/1.1 "Avenir Next", "Segoe UI", sans-serif; }}
.split-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
.blocked {{ border-left: 4px solid var(--blocked); padding: 8px 12px; margin: 10px 0; background: #efe4dc; }}
.meta {{ font: 13px/1.4 "Avenir Next", "Segoe UI", sans-serif; color: #4a463c; }}
.tag {{ font: 11px/1 "Avenir Next", "Segoe UI", sans-serif; letter-spacing: 0.08em; padding: 3px 6px; border: 1px solid currentColor; }}
.tag.adopt {{ color: var(--accent); }}
.tag.improve {{ color: var(--navy); }}
.tag.defer {{ color: var(--warn); }}
.tag.reject {{ color: var(--blocked); }}
svg {{ width: 100%; max-width: 760px; height: auto; background: #faf7ef; border: 1px solid var(--rule); margin: 8px 0 16px; }}
.chart-title {{ font: 13px "Avenir Next", sans-serif; }}
.axis {{ stroke: var(--ink); }}
.grid {{ stroke: #ddd4c2; }}
.tick {{ font: 11px "Avenir Next", sans-serif; fill: #4a463c; }}
details {{ border-top: 1px solid var(--rule); padding: 8px 0; }}
@media (max-width: 800px) {{
  .split-grid {{ grid-template-columns: 1fr; }}
  header, nav, main {{ padding-left: 16px; padding-right: 16px; }}
}}
</style>
</head>
<body>
<header>
  <div class="banner">EXPLORATORY · not acceptance-grade</div>
  <h1>#733 t175u comparative dashboard</h1>
  <p class="sub">Reuse of t170u retrieval outputs and snapshot-bound Graphify graphs. Ranked-file budgets K=5, 10, 24. Lexical retrieval is not hybrid RAG. Production oasdiff mapping is unchanged. Labels remain draft.</p>
  <p class="meta">Generated {html.escape(str(payload.get('generated_at') or ''))} · frozen=false · dual_reviewed=false · approval_status=draft</p>
</header>
<nav role="tablist">
  <button type="button" role="tab" aria-selected="true" data-tab="exec">Executive Summary</button>
  <button type="button" role="tab" aria-selected="false" data-tab="graphify">Graphify Comparison</button>
  <button type="button" role="tab" aria-selected="false" data-tab="oasdiff">oasdiff Comparison</button>
  <button type="button" role="tab" aria-selected="false" data-tab="cases">Detailed Case Results</button>
  <button type="button" role="tab" aria-selected="false" data-tab="adr">Architecture Decisions</button>
  <button type="button" role="tab" aria-selected="false" data-tab="limits">Remaining Limitations</button>
</nav>
<main>
<section id="exec" class="tab active">
  <h2>Executive Summary</h2>
  <div class="cards">
    <div class="card"><span class="meta">Hybrid RAG</span><strong>BLOCKED</strong></div>
    <div class="card"><span class="meta">Held-out lexical R@24</span><strong>{_fmt(rec_lexical)}</strong></div>
    <div class="card"><span class="meta">Held-out G7 R@24</span><strong>{_fmt(rec_g7)}</strong></div>
    <div class="card"><span class="meta">Held-out G1 R@24</span><strong>{_fmt(rec_g1)}</strong></div>
    <div class="card"><span class="meta">Proposed oasdiff accuracy</span><strong>{_fmt(proposed['accuracy'])}</strong></div>
    <div class="card"><span class="meta">Downstream impact</span><strong>UNKNOWN</strong></div>
  </div>
  {graphify_chart}
  {oasdiff_chart}
  <table>
    <thead><tr><th>Decision</th><th>Item</th><th>Rationale</th></tr></thead>
    <tbody>{rec_html}</tbody>
  </table>
</section>
<section id="graphify" class="tab">
  <h2>Graphify Comparison</h2>
  <p>Identical prospective cases and ranked-file budgets. Actual Kernector hybrid RAG, RAG + integrated Graphify, and native Graphify MCP are blocked. Lexical t170u retrieval is the only executed Kernector-side baseline.</p>
  {precision_chart}
  {graphify_chart}
  {''.join(graphify_sections)}
  <h3>Blocked configurations</h3>
  {blocked_html}
</section>
<section id="oasdiff" class="tab">
  <h2>oasdiff Comparison</h2>
  <p>{html.escape(contracts['proposed_mapping'])}</p>
  <p>{html.escape(contracts['adr_0021_conflict'])}</p>
  {oasdiff_chart}
  <table>
    <thead><tr><th>System</th><th>Accuracy</th><th>Precision</th><th>Recall</th><th>F1</th><th>Coverage</th><th>Unknown</th></tr></thead>
    <tbody>
      <tr><td>Native oasdiff</td><td>{_fmt(native['accuracy'])}</td><td>{_fmt(native['precision'])}</td><td>{_fmt(native['recall'])}</td><td>{_fmt(native['f1'])}</td><td>{_fmt(native['coverage'])}</td><td>{_fmt(native['unknown'])}</td></tr>
      <tr><td>Current ADR 0021</td><td>{_fmt(current['accuracy'])}</td><td>{_fmt(current['precision'])}</td><td>{_fmt(current['recall'])}</td><td>{_fmt(current['f1'])}</td><td>{_fmt(current['coverage'])}</td><td>{_fmt(current['unknown'])}</td></tr>
      <tr><td>Proposed mapping</td><td>{_fmt(proposed['accuracy'])}</td><td>{_fmt(proposed['precision'])}</td><td>{_fmt(proposed['recall'])}</td><td>{_fmt(proposed['f1'])}</td><td>{_fmt(proposed['coverage'])}</td><td>{_fmt(proposed['unknown'])}</td></tr>
    </tbody>
  </table>
  <p class="meta">Historical valid pair openai-8fc7f83b-45a7d3cc is scored separately. Validation-negative openai-a9b863bd-8fc7f83b is unscored. Downstream consumer impact is UNKNOWN for {contracts['downstream_impact']['case_count']} rows.</p>
  <table>
    <thead><tr><th>Case</th><th>Gold breaking</th><th>Native</th><th>ADR 0021</th><th>Proposed</th><th>Finding IDs</th><th>Downstream</th></tr></thead>
    <tbody>{''.join(pair_rows)}</tbody>
  </table>
</section>
<section id="cases" class="tab">
  <h2>Detailed Case Results</h2>
  {''.join(case_blocks)}
</section>
<section id="adr" class="tab">
  <h2>Architecture Decisions</h2>
  <ul>
    <li>ADR 0015 workspace-scoped hybrid retrieval remains the production RAG contract. This run could not execute it against snapshot source.</li>
    <li>ADR 0017: evaluation mapping changes stay outside production classify.py without ADR approval.</li>
    <li>ADR 0021 D8 is Accepted. Proposed eval.compat.v2 corrections for deprecated endpoint removal and documentation-only diffs are evaluation-only pending owner approval.</li>
    <li>No new ADR was drafted for this exploratory scoring pass.</li>
  </ul>
</section>
<section id="limits" class="tab">
  <h2>Remaining Limitations</h2>
  <ul>
    <li>This report is EXPLORATORY, not acceptance-grade. Ground Truth labels remain draft and not dual-reviewed.</li>
    <li>Hybrid RAG, RAG+Graphify, Config A ask, claim citations, and native MCP were not executed.</li>
    <li>Graphify indexes were reused, not rebuilt. `--code-only` graphs omit most JSON doctype files.</li>
    <li>Dependency kinds from Graphify do not match prospective Ground Truth kinds; file-pair scoring is the available measurement.</li>
    <li>Held-out cases were scored after the fact and were not used for tuning.</li>
    <li>Historical #733 scores are excluded from this dashboard.</li>
  </ul>
</section>
</main>
<script>
const tabs = document.querySelectorAll('[role="tab"]');
tabs.forEach((button) => {{
  button.addEventListener('click', () => {{
    tabs.forEach((item) => item.setAttribute('aria-selected', 'false'));
    document.querySelectorAll('.tab').forEach((panel) => panel.classList.remove('active'));
    button.setAttribute('aria-selected', 'true');
    document.getElementById(button.dataset.tab).classList.add('active');
  }});
}});
</script>
</body>
</html>
"""


def main() -> None:
    """Compute t175u metrics and write the standalone exploratory dashboard.

    Returns:
        None
    """
    graph_index = load_file_pair_index()
    payload = {
        "run_id": "t175u",
        "issue": 733,
        "acceptance_grade": False,
        "exploratory": True,
        "generated_at": _now(),
        "code": score_code_retrieval(graph_index),
        "contracts": score_contracts(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    html_path = OUT / "comparative_dashboard.html"
    html_text = render_dashboard(payload)
    if "/Users/" in html_text:
        raise RuntimeError("dashboard contains workstation paths")
    html_path.write_text(html_text, encoding="utf-8")
    print(html_path.relative_to(REPO).as_posix())


if __name__ == "__main__":
    main()
