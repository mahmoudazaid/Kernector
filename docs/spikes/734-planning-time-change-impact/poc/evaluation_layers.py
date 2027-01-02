"""Separate Graphify evaluation layers L1, L2, and L3.

L2 code-dependency retrieval is not penalized for missing L3 planning-time
evidence. L2 success does not demonstrate L3 capability.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

L1_GRAPH_CONSTRUCTION = "L1"
L2_CODE_DEPENDENCY_RETRIEVAL = "L2"
L3_PLANNING_TIME_DOWNSTREAM = "L3"
LAYER_NOTES = {
    L1_GRAPH_CONSTRUCTION: (
        "Graph construction scores nodes, relationships, and framework coverage."
    ),
    L2_CODE_DEPENDENCY_RETRIEVAL: (
        "Code-dependency retrieval scores files, classes, functions, and "
        "relationships. Missing L3 evidence is not an L2 failure."
    ),
    L3_PLANNING_TIME_DOWNSTREAM: (
        "Planning-time downstream impact scores requirements, Jira items, "
        "tests, API consumers, and cross-source evidence. L2 success is not "
        "L3 capability."
    ),
}


def _set(values: Iterable[str] | None) -> set[str]:
    return {str(item) for item in (values or []) if str(item)}


def _prf(predicted: set[str], expected: set[str]) -> dict[str, Any]:
    true_positive = len(predicted & expected)
    false_positive = len(predicted - expected)
    false_negative = len(expected - predicted)
    precision = (
        true_positive / (true_positive + false_positive)
        if (true_positive + false_positive)
        else None
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if (true_positive + false_negative)
        else None
    )
    if precision is None or recall is None or (precision + recall) == 0:
        f1 = None if precision is None or recall is None else 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def recall_at_k(ranked: Sequence[str], expected: Iterable[str], k: int) -> float | None:
    """Return Recall@K for a ranked retrieval list.

    Args:
        ranked (Sequence[str]): Ranked retrieved identifiers.
        expected (Iterable[str]): Expected identifiers.
        k (int): Cutoff.

    Returns:
        float | None: Recall@K, or None when there are no expected items.
    """
    gold = _set(expected)
    if not gold:
        return None
    hits = _set(ranked[: max(k, 0)])
    return len(hits & gold) / len(gold)


def score_l1_graph_construction(
    *,
    predicted_nodes: Iterable[str],
    expected_nodes: Iterable[str],
    predicted_relationships: Iterable[str],
    expected_relationships: Iterable[str],
    framework_coverage: float | None = None,
) -> dict[str, Any]:
    """Score L1 graph construction independently of downstream impact.

    Args:
        predicted_nodes (Iterable[str]): Constructed node identifiers.
        expected_nodes (Iterable[str]): Expected node identifiers.
        predicted_relationships (Iterable[str]): Constructed relationships.
        expected_relationships (Iterable[str]): Expected relationships.
        framework_coverage (float | None): Framework relationship coverage.

    Returns:
        dict[str, Any]: L1 scores.
    """
    return {
        "layer": L1_GRAPH_CONSTRUCTION,
        "note": LAYER_NOTES[L1_GRAPH_CONSTRUCTION],
        "nodes": _prf(_set(predicted_nodes), _set(expected_nodes)),
        "relationships": _prf(
            _set(predicted_relationships), _set(expected_relationships)
        ),
        "framework_relationship_coverage": framework_coverage,
        "l3_penalized": False,
    }


def score_l2_code_dependency_retrieval(
    *,
    predicted_files: Iterable[str],
    expected_files: Iterable[str],
    predicted_symbols: Iterable[str] = (),
    expected_symbols: Iterable[str] = (),
    predicted_relationships: Iterable[str] = (),
    expected_relationships: Iterable[str] = (),
    ranked_files: Sequence[str] = (),
    k: int = 10,
    incomplete_labels: bool = False,
) -> dict[str, Any]:
    """Score L2 code-dependency retrieval without L3 penalties.

    Incomplete labels are not treated as false positives or false negatives.

    Args:
        predicted_files (Iterable[str]): Retrieved files.
        expected_files (Iterable[str]): Expected impacted files.
        predicted_symbols (Iterable[str]): Retrieved classes or functions.
        expected_symbols (Iterable[str]): Expected classes or functions.
        predicted_relationships (Iterable[str]): Retrieved relationships.
        expected_relationships (Iterable[str]): Expected relationships.
        ranked_files (Sequence[str]): Ranked file retrieval list.
        k (int): Recall@K cutoff.
        incomplete_labels (bool): Skip scoring unverified labels as FP/FN.

    Returns:
        dict[str, Any]: L2 scores.
    """
    if incomplete_labels:
        return {
            "layer": L2_CODE_DEPENDENCY_RETRIEVAL,
            "note": LAYER_NOTES[L2_CODE_DEPENDENCY_RETRIEVAL],
            "status": "incomplete_labels",
            "files": None,
            "symbols": None,
            "relationships": None,
            "recall_at_k": None,
            "false_positives_scored": False,
            "false_negatives_scored": False,
            "l3_penalized": False,
            "l2_success_is_l3_capability": False,
        }
    files = _prf(_set(predicted_files), _set(expected_files))
    return {
        "layer": L2_CODE_DEPENDENCY_RETRIEVAL,
        "note": LAYER_NOTES[L2_CODE_DEPENDENCY_RETRIEVAL],
        "status": "scored",
        "files": files,
        "symbols": _prf(_set(predicted_symbols), _set(expected_symbols)),
        "relationships": _prf(
            _set(predicted_relationships), _set(expected_relationships)
        ),
        "recall_at_k": recall_at_k(ranked_files or list(predicted_files), expected_files, k),
        "false_positives": files["false_positive"],
        "context_noise": files["false_positive"],
        "false_positives_scored": True,
        "false_negatives_scored": True,
        "l3_penalized": False,
        "l2_success_is_l3_capability": False,
    }


def score_l3_planning_time_downstream(
    *,
    predicted_requirements: Iterable[str] = (),
    expected_requirements: Iterable[str] | None = None,
    predicted_work_items: Iterable[str] = (),
    expected_work_items: Iterable[str] | None = None,
    predicted_tests: Iterable[str] = (),
    expected_tests: Iterable[str] | None = None,
    predicted_consumers: Iterable[str] = (),
    expected_consumers: Iterable[str] | None = None,
    missing_evidence: Iterable[str] = (),
) -> dict[str, Any]:
    """Score L3 downstream impact independently of L2 retrieval.

    Missing historical snapshots or consumer evidence stay blockers.

    Args:
        predicted_requirements (Iterable[str]): Predicted requirement impacts.
        expected_requirements (Iterable[str] | None): Expected requirements.
        predicted_work_items (Iterable[str]): Predicted Jira impacts.
        expected_work_items (Iterable[str] | None): Expected work items.
        predicted_tests (Iterable[str]): Predicted test impacts.
        expected_tests (Iterable[str] | None): Expected tests.
        predicted_consumers (Iterable[str]): Predicted API consumers.
        expected_consumers (Iterable[str] | None): Expected consumers.
        missing_evidence (Iterable[str]): Recorded blockers.

    Returns:
        dict[str, Any]: L3 scores or blockers.
    """
    blockers = [str(item) for item in missing_evidence if str(item)]
    blocked = bool(blockers) or expected_work_items is None
    return {
        "layer": L3_PLANNING_TIME_DOWNSTREAM,
        "note": LAYER_NOTES[L3_PLANNING_TIME_DOWNSTREAM],
        "status": "blocked_missing_evidence" if blocked else "scored",
        "requirements": None
        if expected_requirements is None
        else _prf(_set(predicted_requirements), _set(expected_requirements)),
        "work_items": None
        if expected_work_items is None
        else _prf(_set(predicted_work_items), _set(expected_work_items)),
        "tests": None
        if expected_tests is None
        else _prf(_set(predicted_tests), _set(expected_tests)),
        "api_consumers": None
        if expected_consumers is None
        else _prf(_set(predicted_consumers), _set(expected_consumers)),
        "missing_evidence": blockers,
        "l2_success_is_l3_capability": False,
    }


def separate_layer_report(
    *,
    l1: Mapping[str, Any] | None = None,
    l2: Mapping[str, Any] | None = None,
    l3: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a three-layer report that keeps L2 and L3 distinct.

    Args:
        l1 (Mapping[str, Any] | None): L1 result.
        l2 (Mapping[str, Any] | None): L2 result.
        l3 (Mapping[str, Any] | None): L3 result.

    Returns:
        dict[str, Any]: Combined layer report.
    """
    return {
        "L1": dict(l1 or {}),
        "L2": dict(l2 or {}),
        "L3": dict(l3 or {}),
        "do_not_penalize_l2_for_missing_l3": True,
        "l2_success_is_not_l3_capability": True,
    }
