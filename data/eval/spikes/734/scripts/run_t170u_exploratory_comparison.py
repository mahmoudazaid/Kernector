#!/usr/bin/env python3
"""t170u bounded exploratory comparison for #733.

Evaluation-only. Uses identical prospective queries and OpenAPI pair bytes.
Does not freeze labels, overwrite historical #733 results, or tune held-out
cases. File retrieval is not treated as end-to-end impact classification.
"""

from __future__ import annotations

import json
import sys
import time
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

from domain.contract_change.models import fingerprint_contract_document  # noqa: E402
from infrastructure.contract_change.classify import classify_oasdiff_result  # noqa: E402
from infrastructure.contract_change.delta import coverage_miss_for_specs  # noqa: E402
from infrastructure.contract_change.opaque import opaque_surfaces_differ  # noqa: E402
from infrastructure.contract_change.runner import OfflineOasdiffRunner  # noqa: E402
from poc.graphify_cli import default_graphify_bin  # noqa: E402
from poc.graphify_eval_variants import GraphSet, retrieve_variant  # noqa: E402
from poc.improved_integrated_retrieval import (  # noqa: E402
    retrieve_lexical_files,
    unique_files,
)
from poc.oasdiff_eval_policy import POLICY_VERSION  # noqa: E402
from poc.oasdiff_eval_scoring import evaluation_classification  # noqa: E402
from shared.scoring.code_dependency_methodology import score_set_overlap  # noqa: E402
from shared.snapshots.source_snapshot import dump_json  # noqa: E402
from shared.validation.packages import load_json  # noqa: E402

OUT = (
    SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t170u"
)
CODE_PKG = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2"
API_PKG = EVAL_ROOT / "benchmarks" / "api_contract" / "v2"
DOWNSTREAM_PKG = EVAL_ROOT / "benchmarks" / "api_downstream_impact" / "v2"
GRAPHS = GraphSet(
    shopnova=SPIKE_EVAL
    / ".run"
    / "graphify"
    / "shopnova_snapshot_v1_codeonly"
    / "graphify-out"
    / "graph.json",
    erpnext=SPIKE_EVAL
    / ".run"
    / "graphify"
    / "t170u_erpnext_snapshot_codeonly"
    / "graphify-out"
    / "graph.json",
    frappe=SPIKE_EVAL
    / ".run"
    / "graphify"
    / "t170u_frappe_pin_codeonly"
    / "graphify-out"
    / "graph.json",
)
SOURCE_ROOTS = {
    "shopnova": SPIKE_EVAL / ".run" / "snapshots" / "shopnova_v1",
    "erpnext": SPIKE_EVAL / ".run" / "graphify" / "t170u_erpnext_snapshot_codeonly",
    "frappe": SPIKE_EVAL / ".run" / "graphify" / "t170u_frappe_pin_codeonly",
}
FILE_BUDGET = 24
UNSCORED_VALIDATION_NEGATIVE = "openai-a9b863bd-8fc7f83b"
HISTORICAL_VALID_PAIR = "openai-8fc7f83b-45a7d3cc"


def _now() -> str:
    """Return an RFC 3339 UTC timestamp.

    Returns:
        str: Timestamp ending in ``Z``.
    """
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _paths_from_rows(rows: Iterable[object] | None) -> list[str]:
    """Collect unique path values from labeled rows or strings.

    Args:
        rows (Iterable[object] | None): Impact, evidence, or test rows.

    Returns:
        list[str]: Ordered unique paths.
    """
    files: list[str] = []
    seen: set[str] = set()
    for item in rows or []:
        if isinstance(item, Mapping):
            path = str(item.get("path") or "")
        else:
            path = str(item)
        if not path or path in seen:
            continue
        seen.add(path)
        files.append(path)
    return files


def prospective_retrieval_gold(case: Mapping[str, object]) -> list[str]:
    """Return retrieval gold for a prospective code-dependency case.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.

    Returns:
        list[str]: Required, supporting, and verified test files.
    """
    files = _paths_from_rows(case.get("expected_impacts"))  # type: ignore[arg-type]
    for path in _paths_from_rows(case.get("supporting_evidence")):  # type: ignore[arg-type]
        if path not in files:
            files.append(path)
    for path in _paths_from_rows(case.get("expected_tests")):  # type: ignore[arg-type]
        if path not in files:
            files.append(path)
    for path in case.get("verified_retrieval_files") or []:
        text = str(path)
        if text and text not in files:
            files.append(text)
    return files


def prospective_impact_gold(case: Mapping[str, object]) -> list[str]:
    """Return required-impact files for a prospective case.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.

    Returns:
        list[str]: Required impact paths.
    """
    return _paths_from_rows(case.get("expected_impacts"))  # type: ignore[arg-type]


def prospective_dependency_gold(case: Mapping[str, object]) -> list[str]:
    """Return prospective dependency gold as ``source->kind->target``.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.

    Returns:
        list[str]: Canonical dependency identifiers.
    """
    edges: list[str] = []
    for edge in case.get("expected_dependencies") or []:
        if not isinstance(edge, Mapping):
            continue
        source = str(edge.get("source") or edge.get("source_file") or "")
        kind = str(edge.get("kind") or edge.get("relationship") or "")
        target = str(edge.get("target") or edge.get("target_file") or "")
        if source and kind and target:
            edges.append(f"{source}->{kind}->{target}")
    return edges


def prospective_possible_files(case: Mapping[str, object]) -> list[str]:
    """Return possible-impact files that are neither required nor penalized.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.

    Returns:
        list[str]: Possible impact paths.
    """
    return _paths_from_rows(case.get("possible_impacts"))  # type: ignore[arg-type]


def normalize_source_path(path: str, *, repo: str = "") -> str:
    """Normalize a retrieved source path onto Ground Truth package paths.

    Args:
        path (str): Retrieved file path.
        repo (str): Optional repository key.

    Returns:
        str: Package-relative path. Absolute workstation paths are discarded.
    """
    text = str(path or "").replace("\\", "/").strip()
    if not text:
        return ""
    if text.startswith("/"):
        for marker in (
            "/shopnova/",
            "/erpnext/",
            "/frappe/",
            "/playwright/",
            "/scripts/",
        ):
            index = text.find(marker)
            if index >= 0:
                text = text[index + 1 :]
                break
        else:
            return ""
    if text.startswith(("shopnova/", "erpnext/", "frappe/", "playwright/")):
        return text
    if repo == "shopnova":
        if text.startswith("scripts/"):
            return f"shopnova/{text}"
        return f"shopnova/{text}" if not text.startswith("shopnova/") else text
    if repo in {"erpnext", "frappe"} and not text.startswith(f"{repo}/"):
        return f"{repo}/{text}"
    return text


def _unscored(reason: str) -> dict[str, object]:
    """Return an unscored dimension payload.

    Args:
        reason (str): Why the dimension was not scored.

    Returns:
        dict[str, object]: Unscored score object.
    """
    return {
        "scored": False,
        "reason": reason,
        "true_positive": 0,
        "false_positive": 0,
        "false_negative": 0,
        "true_negative": 0,
    }


def score_prospective_case(
    case: Mapping[str, object],
    *,
    predicted_retrieval: Iterable[str] | None = None,
    predicted_dependencies: Iterable[str] | None = None,
    predicted_impact: Iterable[str] | None = None,
) -> dict[str, object]:
    """Score one prospective case on independent methodology dimensions.

    Args:
        case (Mapping[str, object]): Prospective Ground Truth case.
        predicted_retrieval (Iterable[str] | None): Retrieved files.
        predicted_dependencies (Iterable[str] | None): Predicted edges.
        predicted_impact (Iterable[str] | None): Classified impact files.

    Returns:
        dict[str, object]: Per-dimension scores.
    """
    possible = prospective_possible_files(case)
    retrieval_gold = prospective_retrieval_gold(case)
    if predicted_retrieval is None:
        retrieval = _unscored("no_retrieval_predictions")
    elif not retrieval_gold:
        retrieval = _unscored("empty_gold")
    else:
        retrieval = score_set_overlap(
            predicted_retrieval,
            retrieval_gold,
            possible=possible,
        )

    dependency_gold = prospective_dependency_gold(case)
    if predicted_dependencies is None:
        dependency = _unscored("no_dependency_predictions")
    elif not dependency_gold:
        dependency = _unscored("empty_gold")
    else:
        dependency = score_set_overlap(predicted_dependencies, dependency_gold)

    impact_gold = prospective_impact_gold(case)
    if not impact_gold:
        impact = _unscored("empty_gold")
    elif predicted_impact is None:
        impact = _unscored("no_impact_predictions")
    else:
        impact = score_set_overlap(
            predicted_impact,
            impact_gold,
            possible=possible,
        )
    return {
        "retrieval": retrieval,
        "dependency_accuracy": dependency,
        "end_to_end_impact": impact,
    }


def _prf(score: Mapping[str, object]) -> dict[str, float | None]:
    """Compute precision, recall, and F1 from a scored overlap payload.

    Args:
        score (Mapping[str, object]): Overlap counts.

    Returns:
        dict[str, float | None]: Precision, recall, and F1.
    """
    tp = int(score.get("true_positive") or 0)
    fp = int(score.get("false_positive") or 0)
    fn = int(score.get("false_negative") or 0)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = None
    if precision is not None and recall is not None:
        f1 = 0.0 if (precision + recall) == 0 else 2 * precision * recall / (precision + recall)
    return {"precision": precision, "recall": recall, "f1": f1}


def _mean(values: list[float]) -> float | None:
    """Return the arithmetic mean, or ``None`` when empty.

    Args:
        values (list[float]): Numeric samples.

    Returns:
        float | None: Mean value.
    """
    if not values:
        return None
    return sum(values) / len(values)


def _aggregate(rows: list[dict[str, Any]], dimension: str) -> dict[str, Any]:
    """Aggregate one scoring dimension across cases.

    Args:
        rows (list[dict[str, Any]]): Per-case result rows.
        dimension (str): Dimension key.

    Returns:
        dict[str, Any]: Scored counts and mean metrics.
    """
    scored = [row["scores"][dimension] for row in rows if row["scores"][dimension]["scored"]]
    unscored = [
        row["scores"][dimension]["reason"]
        for row in rows
        if not row["scores"][dimension]["scored"]
    ]
    metrics = [_prf(item) for item in scored]
    return {
        "n_cases": len(rows),
        "n_scored": len(scored),
        "n_unscored": len(unscored),
        "unscored_reasons": sorted(set(unscored)),
        "mean_precision": _mean(
            [item["precision"] for item in metrics if item["precision"] is not None]
        ),
        "mean_recall": _mean(
            [item["recall"] for item in metrics if item["recall"] is not None]
        ),
        "mean_f1": _mean([item["f1"] for item in metrics if item["f1"] is not None]),
        "true_positive": sum(int(item.get("true_positive") or 0) for item in scored),
        "false_positive": sum(int(item.get("false_positive") or 0) for item in scored),
        "false_negative": sum(int(item.get("false_negative") or 0) for item in scored),
    }


def _repo_from_hit(hit: Any) -> str:
    """Infer the repository key from a Graphify hit.

    Args:
        hit (Any): Graphify hit.

    Returns:
        str: ``shopnova``, ``erpnext``, ``frappe``, or empty.
    """
    blob = " ".join(
        [
            str(getattr(hit, "repo_id", "") or ""),
            str(getattr(hit, "graph_path", "") or ""),
        ]
    ).lower()
    if "shopnova" in blob:
        return "shopnova"
    if "erpnext" in blob:
        return "erpnext"
    if "frappe" in blob:
        return "frappe"
    return ""


def _normalized_graphify_files(retrieval: Any) -> list[str]:
    """Return unique normalized files from a Graphify retrieval.

    Args:
        retrieval (Any): Graphify retrieval result.

    Returns:
        list[str]: Ordered unique package-relative files.
    """
    files: list[str] = []
    seen: set[str] = set()
    by_file = {str(hit.source_file or ""): hit for hit in retrieval.hits}
    for raw in unique_files(retrieval):
        hit = by_file.get(raw)
        repo = _repo_from_hit(hit) if hit is not None else ""
        path = normalize_source_path(raw, repo=repo)
        if not path or path in seen:
            continue
        seen.add(path)
        files.append(path)
    return files


def _yaml_to_json_bytes(path: Path) -> bytes:
    """Convert an OpenAPI YAML file to compact JSON bytes.

    Args:
        path (Path): Spec path.

    Returns:
        bytes: UTF-8 JSON document.
    """
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        payload = {}
    return json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")


def _engine_findings(stdout: str) -> list[dict[str, Any]]:
    """Parse oasdiff changelog findings without recording spec bodies.

    Args:
        stdout (str): Engine stdout.

    Returns:
        list[dict[str, Any]]: Finding identifiers and levels.
    """
    try:
        payload = json.loads(stdout or "[]")
    except json.JSONDecodeError:
        return []
    if isinstance(payload, dict):
        payload = payload.get("changes") or payload.get("breaking") or []
    if not isinstance(payload, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, dict):
            rows.append({"id": str(item.get("id") or ""), "level": item.get("level")})
    return rows


def _native_oasdiff_prediction(exit_code: int | None, timed_out: bool) -> bool | None:
    """Map native oasdiff exit status to a breaking prediction.

    Args:
        exit_code (int | None): Engine exit code.
        timed_out (bool): Whether the engine timed out.

    Returns:
        bool | None: True when native oasdiff reports breaking, else None if unknown.
    """
    if timed_out or exit_code not in {0, 1}:
        return None
    return exit_code == 1


def _breaking_flag(classification: str | None) -> bool | None:
    """Convert a classification label to a breaking flag.

    Args:
        classification (str | None): ``breaking``, ``non_breaking``, or other.

    Returns:
        bool | None: Breaking flag, or None when unclassified.
    """
    if classification == "breaking":
        return True
    if classification == "non_breaking":
        return False
    return None


def _confusion(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    """Score binary breaking predictions against draft gold.

    Args:
        rows (list[dict[str, Any]]): Pair result rows.
        key (str): Prediction field name.

    Returns:
        dict[str, Any]: Confusion counts and accuracy.
    """
    tp = fp = fn = tn = unknown = 0
    for row in rows:
        if not row.get("scored"):
            continue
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
        "accuracy": (tp + tn) / classified if classified else None,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _run_code_retrieval() -> dict[str, Any]:
    """Run identical-query file retrieval for the three Graphify/RAG systems.

    Returns:
        dict[str, Any]: Per-system case results and split metrics.
    """
    cases = load_json(CODE_PKG / "cases.json")["cases"]
    labels = {
        item["case_id"]: item for item in load_json(CODE_PKG / "ground_truth.json")["cases"]
    }
    graphify_bin = default_graphify_bin(REPO)
    systems = {
        "kernector_rag": "lexical_file_retrieval",
        "native_graphify": "G1",
        "integrated_graphify": "G7",
    }
    results: dict[str, Any] = {
        "query_source": "benchmarks/code_dependencies/v2/cases.json",
        "file_budget": FILE_BUDGET,
        "identical_inputs": True,
        "graphs": {
            "shopnova": "shopnova_snapshot_v1_codeonly",
            "erpnext": "t170u_erpnext_snapshot_codeonly",
            "frappe": "t170u_frappe_pin_codeonly",
        },
        "systems": {},
        "blockers": {
            "config_a_ask_pipeline": (
                "Prospective scenarios have no reconstructable planning-time "
                "ticket snapshots. Full Config A ask/impact classification was "
                "not executed."
            ),
            "config_g_native_mcp_session": (
                "No authorized recorded Graphify MCP + Claude + Jira session. "
                "jira CLI is absent. Native Graphify CLI retrieval (G1) was "
                "executed instead of simulating Config G."
            ),
        },
    }
    for system, variant in systems.items():
        rows: list[dict[str, Any]] = []
        for case in cases:
            query = str(case["query"])
            started = time.perf_counter()
            error = None
            files: list[str] = []
            try:
                if system == "kernector_rag":
                    raw_files = retrieve_lexical_files(
                        query=query,
                        roots=SOURCE_ROOTS,
                        file_budget=FILE_BUDGET,
                    )
                    files = [
                        normalize_source_path(path, repo=path.split("/", 1)[0])
                        for path in raw_files
                    ]
                    files = [path for path in files if path]
                else:
                    retrieval, _meta = retrieve_variant(
                        variant=variant,
                        query=query,
                        graphs=GRAPHS,
                        graphify_bin=graphify_bin,
                        file_budget=FILE_BUDGET,
                    )
                    files = _normalized_graphify_files(retrieval)
            except Exception as exc:  # noqa: BLE001
                error = type(exc).__name__
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
            label = labels[case["case_id"]]
            scores = score_prospective_case(
                label,
                predicted_retrieval=files if error is None else None,
                predicted_dependencies=None,
                predicted_impact=None,
            )
            rows.append(
                {
                    "case_id": case["case_id"],
                    "split": case["split"],
                    "query": query,
                    "retrieved_files": files,
                    "error": error,
                    "elapsed_ms": elapsed_ms,
                    "scores": scores,
                }
            )
        results["systems"][system] = {
            "variant": variant,
            "cases": rows,
            "metrics": {
                split: {
                    "retrieval": _aggregate(
                        [row for row in rows if row["split"] == split],
                        "retrieval",
                    ),
                    "dependency_accuracy": _aggregate(
                        [row for row in rows if row["split"] == split],
                        "dependency_accuracy",
                    ),
                    "end_to_end_impact": _aggregate(
                        [row for row in rows if row["split"] == split],
                        "end_to_end_impact",
                    ),
                }
                for split in ("tuning", "held_out")
            },
        }
    return results


def _gt_pairs() -> dict[str, dict[str, Any]]:
    """Index api_contract v2 Ground Truth by case id.

    Returns:
        dict[str, dict[str, Any]]: Labels keyed by case id.
    """
    payload = load_json(API_PKG / "ground_truth.json")
    rows: list[dict[str, Any]] = []
    labels = payload.get("labels") or {}
    if isinstance(labels, Mapping):
        for key in ("pairs", "controlled_pairs"):
            value = labels.get(key)
            if isinstance(value, list):
                rows.extend(item for item in value if isinstance(item, dict))
    for key in ("cases", "pairs", "controlled_pairs", "historical_pairs"):
        value = payload.get(key)
        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))
        elif isinstance(value, Mapping) and isinstance(value.get("pairs"), list):
            rows.extend(item for item in value["pairs"] if isinstance(item, dict))
    return {str(item["case_id"]): item for item in rows if item.get("case_id")}


def _run_oasdiff() -> dict[str, Any]:
    """Run native oasdiff and Kernector ADR 0021 mapping on identical pair bytes.

    Returns:
        dict[str, Any]: Pair results and contract-classification metrics.
    """
    cases = load_json(API_PKG / "cases.json")
    labels = _gt_pairs()
    runner = OfflineOasdiffRunner()
    pair_rows: list[dict[str, Any]] = []
    selected = [
        pair
        for pair in cases["historical_pairs"]
        if pair["case_id"] in {HISTORICAL_VALID_PAIR, UNSCORED_VALIDATION_NEGATIVE}
    ] + list(cases["controlled_pairs"])
    for pair in selected:
        case_id = str(pair["case_id"])
        label = labels.get(case_id) or {}
        expected = label.get("expected_breaking")
        if case_id == UNSCORED_VALIDATION_NEGATIVE:
            pair_rows.append(
                {
                    "case_id": case_id,
                    "revision_kind": pair.get("revision_kind"),
                    "scored": False,
                    "reason": "validation_negative",
                    "expected_breaking": expected,
                    "native_predicted_breaking": None,
                    "kernector_predicted_breaking": None,
                    "eval_compat_v2_predicted_breaking": None,
                    "downstream_impact": "UNKNOWN",
                }
            )
            continue
        baseline = _yaml_to_json_bytes(EVAL_ROOT / str(pair["baseline_spec"]))
        candidate = _yaml_to_json_bytes(EVAL_ROOT / str(pair["candidate_spec"]))
        started = time.perf_counter()
        engine = runner.run_changelog(
            baseline=baseline,
            candidate=candidate,
            timeout_seconds=60.0,
        )
        findings = _engine_findings(engine.stdout)
        native_pred = _native_oasdiff_prediction(engine.exit_code, engine.timed_out)
        opaque = opaque_surfaces_differ(baseline, candidate)
        coverage_miss = coverage_miss_for_specs(baseline, candidate)
        mapped = classify_oasdiff_result(
            exit_code=engine.exit_code,
            stdout=engine.stdout,
            stderr=engine.stderr,
            timed_out=engine.timed_out,
            truncated=engine.truncated,
            transient=engine.transient,
            transient_message=engine.transient_message,
            baseline_fingerprint=fingerprint_contract_document(baseline),
            candidate_fingerprint=fingerprint_contract_document(candidate),
            opaque_mismatch=opaque,
            coverage_miss=coverage_miss,
        )
        kernector_class = None
        if mapped.durable and mapped.evidence is not None:
            kernector_class = str(mapped.evidence.classification.value)
        overlay = evaluation_classification(
            change_ids=[item["id"] for item in findings],
            baseline=json.loads(baseline),
            candidate=json.loads(candidate),
        )
        pair_rows.append(
            {
                "case_id": case_id,
                "revision_kind": pair.get("revision_kind"),
                "scored": expected is not None,
                "reason": "ok" if expected is not None else "unlabeled",
                "expected_breaking": expected,
                "native_exit_code": engine.exit_code,
                "native_timed_out": engine.timed_out,
                "native_finding_ids": [item["id"] for item in findings],
                "native_predicted_breaking": native_pred,
                "kernector_classification": kernector_class,
                "kernector_predicted_breaking": _breaking_flag(kernector_class),
                "eval_compat_v2_classification": overlay.get("classification"),
                "eval_compat_v2_predicted_breaking": overlay.get("predicted_breaking"),
                "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
                "downstream_impact": "UNKNOWN",
            }
        )
    scored_rows = [row for row in pair_rows if row.get("scored")]
    controlled = [
        row
        for row in scored_rows
        if row.get("revision_kind") == "controlled_revision_pair"
    ]
    historical = [
        row
        for row in scored_rows
        if row.get("revision_kind") == "historical_public_revision_pair"
    ]
    downstream = load_json(DOWNSTREAM_PKG / "cases.json")
    downstream_ids = [
        str(item.get("case_id") or item.get("api_case_id") or "")
        for item in (
            downstream.get("cases")
            or downstream.get("rows")
            or downstream.get("impacts")
            or []
        )
    ]
    return {
        "identical_inputs": True,
        "engine": "native oasdiff via OfflineOasdiffRunner",
        "kernector_mapping": "ADR 0021 classify_oasdiff_result",
        "evaluation_overlay": POLICY_VERSION,
        "pairs": pair_rows,
        "contract_classification": {
            "controlled": {
                "native_oasdiff": _confusion(controlled, "native_predicted_breaking"),
                "kernector_mapping": _confusion(
                    controlled, "kernector_predicted_breaking"
                ),
                "eval_compat_v2_overlay": _confusion(
                    controlled, "eval_compat_v2_predicted_breaking"
                ),
            },
            "historical_valid": {
                "native_oasdiff": _confusion(historical, "native_predicted_breaking"),
                "kernector_mapping": _confusion(
                    historical, "kernector_predicted_breaking"
                ),
                "eval_compat_v2_overlay": _confusion(
                    historical, "eval_compat_v2_predicted_breaking"
                ),
            },
        },
        "end_to_end_impact": {
            "scored": False,
            "reason": "downstream_unknown",
            "downstream_case_count": len([item for item in downstream_ids if item]),
            "note": (
                "API consumer impact remains UNKNOWN. Contract classification "
                "is not treated as end-to-end downstream impact."
            ),
        },
    }


def _assert_no_workstation_paths(payload: object) -> None:
    """Fail if an artifact payload contains workstation absolute paths.

    Args:
        payload (object): JSON-serializable artifact.

    Raises:
        ValueError: A ``/Users/`` path was found.
    """
    blob = json.dumps(payload, ensure_ascii=True)
    if "/Users/" in blob or "/home/" in blob:
        raise ValueError("exploratory artifact contains a workstation path")


def main() -> int:
    """Run the bounded exploratory comparison and write diagnostic artifacts.

    Returns:
        int: Process exit code.
    """
    missing = [str(path) for path in GRAPHS.all_graphs() if not path.is_file()]
    if missing:
        raise SystemExit("missing snapshot-bound Graphify graphs")
    for root in SOURCE_ROOTS.values():
        if not root.is_dir():
            raise SystemExit("missing snapshot or pin source root")
    OUT.mkdir(parents=True, exist_ok=True)
    started = _now()
    code = _run_code_retrieval()
    contracts = _run_oasdiff()
    summary = {
        "acceptance_grade": False,
        "approval_status": "draft",
        "completed_at": _now(),
        "diagnostic_only": True,
        "frozen": False,
        "held_out_used_for_tuning": False,
        "historical_results_overwritten": False,
        "identical_inputs": True,
        "run_id": "t170u",
        "started_at": started,
        "temporal_label": "prospective",
        "code_retrieval": {
            system: payload["metrics"]
            for system, payload in code["systems"].items()
        },
        "code_blockers": code["blockers"],
        "contract_classification": contracts["contract_classification"],
        "end_to_end_impact": {
            "code": {
                system: {
                    split: payload["metrics"][split]["end_to_end_impact"]
                    for split in ("tuning", "held_out")
                }
                for system, payload in code["systems"].items()
            },
            "api": contracts["end_to_end_impact"],
        },
    }
    artifacts = {
        "code_retrieval.json": code,
        "contract_classification.json": contracts,
        "summary.json": summary,
    }
    for name, payload in artifacts.items():
        _assert_no_workstation_paths(payload)
        (OUT / name).write_text(dump_json(payload), encoding="utf-8")
    readme = "\n".join(
        [
            "# t170u exploratory comparison",
            "",
            "Diagnostic only. Not acceptance-grade. Labels remain draft and unfrozen.",
            "Historical #733 results and the canonical dashboard were not overwritten.",
            "Held-out cases were scored after retrieval and were not used for tuning.",
            "",
            "Code systems used identical `cases.json` queries and snapshot/pin trees:",
            "- Kernector RAG: lexical file retrieval baseline",
            "- Native Graphify: G1 CLI retrieval",
            "- Integrated Graphify: G7",
            "",
            "Retrieval, dependency, and contract-classification metrics are separate",
            "from end-to-end impact. File retrieval was not scored as impact.",
            "Dependency edges were not predicted, so dependency accuracy is unscored.",
            "Keep/preserve cases with empty required impact gold stay unscored.",
            "API downstream impact remains UNKNOWN and unscored.",
            "",
            "Config A ask/impact classification and Config G MCP session were blocked",
            "rather than simulated. See `code_retrieval.json` blockers.",
            "",
        ]
    )
    (OUT / "README.md").write_text(readme, encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
