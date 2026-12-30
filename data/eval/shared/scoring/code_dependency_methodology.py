"""Separate scoring helpers for planning-time code-dependency evaluation.

Retrieval relevance, dependency accuracy, and end-to-end impact accuracy
are scored independently. Only ``REQUIRED_IMPACT`` entities are mandatory
recall targets. ``POSSIBLE_IMPACT`` entities are optional alternatives and
are never false positives or false negatives. Unknown impacts are abstained,
not treated as true negatives. ``NOT_APPLICABLE`` cases are excluded from
accuracy. Test-evidence and diagnostic cases are excluded from acceptance
scoring without becoming true negatives. Empty retrieval gold stays
unscored and is not a true negative. Supporting evidence and verified
dependencies are not gold impact labels.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping, Sequence

from shared.schemas.code_dependency_methodology import (
    EXCLUDED_FROM_ACCEPTANCE,
    NOT_A_DEPENDENCY_EDGE,
    NOT_APPLICABLE_STATUS,
    SCORING_DIMENSIONS,
    UNCONFIRMED_APPLICABILITY,
    UNKNOWN_IMPACT_STATUS,
)

_TEST_ID = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")


def _as_set(values: Iterable[str] | None) -> set[str]:
    return {str(item) for item in (values or []) if str(item)}


def _block_entities(case: Mapping[str, object], key: str) -> set[str]:
    block = case.get(key)
    if not isinstance(block, Mapping):
        return set()
    entities: set[str] = set()
    for field in ("entities", "files", "classes", "functions", "tests"):
        entities.update(_as_set(block.get(field) or []))
    return entities


def score_set_overlap(
    predicted: Iterable[str] | None,
    gold: Iterable[str] | None,
    *,
    unknown: Iterable[str] | None = None,
    possible: Iterable[str] | None = None,
    applicability: str = "APPLICABLE",
) -> dict[str, object]:
    """Score predicted entities against a gold set.

    Args:
        predicted (Iterable[str] | None): Predicted entity identifiers.
        gold (Iterable[str] | None): Gold entity identifiers for one dimension.
        unknown (Iterable[str] | None): Entities whose impact is unresolved.
            Keyword-only. Defaults to ``None``.
        possible (Iterable[str] | None): Optional alternative entities that
            are neither required nor penalized. Keyword-only. Defaults to
            ``None``.
        applicability (str): Case applicability. Keyword-only. Defaults to
            ``APPLICABLE``.

    Returns:
        dict[str, object]: Counts, abstentions, and whether the case is scored.
    """
    if applicability == NOT_APPLICABLE_STATUS:
        return {
            "scored": False,
            "reason": NOT_APPLICABLE_STATUS,
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "true_negative": 0,
            "unknown_abstained": [],
            "possible_matched": [],
        }
    predicted_set = _as_set(predicted)
    unknown_set = _as_set(unknown)
    possible_set = _as_set(possible) - unknown_set
    scored_gold = _as_set(gold) - unknown_set - possible_set
    scored_predicted = predicted_set - unknown_set - possible_set
    true_positive = len(scored_predicted & scored_gold)
    false_positive = len(scored_predicted - scored_gold)
    false_negative = len(scored_gold - scored_predicted)
    return {
        "scored": True,
        "reason": "ok",
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": 0,
        "unknown_abstained": sorted(unknown_set),
        "unknown_is_not_true_negative": True,
        "unknown_status": UNKNOWN_IMPACT_STATUS,
        "possible_matched": sorted(predicted_set & possible_set),
    }


def impact_gold_entities(case: Mapping[str, object]) -> list[str]:
    """Return mandatory end-to-end impact gold entities.

    Possible impacts, supporting evidence, verified dependencies, candidate
    inventories, and unrelated entities are excluded.

    Args:
        case (Mapping[str, object]): Ground Truth case.

    Returns:
        list[str]: Required impact files, classes, functions, and tests.
    """
    gold: list[str] = []
    for key in (
        "expected_impacted_source_files",
        "expected_classes",
        "expected_functions",
        "expected_impacted_tests",
    ):
        values = case.get(key) or []
        if isinstance(values, Sequence) and not isinstance(values, (str, bytes)):
            gold.extend(str(item) for item in values)
    excluded = _block_entities(case, "supporting_evidence") | _block_entities(
        case, "possible_impact"
    )
    return [item for item in gold if item not in excluded]


def possible_impact_entities(case: Mapping[str, object]) -> list[str]:
    """Return optional implementation-dependent impact entities.

    Args:
        case (Mapping[str, object]): Ground Truth case.

    Returns:
        list[str]: Sorted ``POSSIBLE_IMPACT`` entity identifiers.
    """
    return sorted(_block_entities(case, "possible_impact"))


def retrieval_gold_files(case: Mapping[str, object]) -> list[str]:
    """Return retrieval-relevance gold file paths.

    Retrieval may include required impact files, supporting evidence files, and
    independently verified retrieval files kept after an impact label moves to
    possible. Candidate inventories are not retrieval gold.

    Args:
        case (Mapping[str, object]): Ground Truth case.

    Returns:
        list[str]: Unique file paths for retrieval scoring.
    """
    files = [str(item) for item in (case.get("expected_impacted_source_files") or [])]
    supporting = case.get("supporting_evidence")
    if isinstance(supporting, dict):
        for item in supporting.get("files") or []:
            files.append(str(item))
    for item in case.get("verified_retrieval_files") or []:
        files.append(str(item))
    return list(dict.fromkeys(files))


def dependency_gold_edges(case: Mapping[str, object]) -> list[str]:
    """Return verified dependency gold edges as ``source->target`` strings.

    Whitelisted-method exposure is not a dependency edge.

    Args:
        case (Mapping[str, object]): Ground Truth case.

    Returns:
        list[str]: Canonical verified dependency identifiers.
    """
    edges: list[str] = []
    verified = case.get("verified_dependencies")
    if isinstance(verified, dict):
        records = list(verified.get("edges") or [])
    elif isinstance(verified, list):
        records = list(verified)
    else:
        records = list(case.get("direct_dependencies") or [])
    for edge in records:
        if not isinstance(edge, Mapping):
            continue
        relationship = str(edge.get("relationship") or "")
        if relationship in NOT_A_DEPENDENCY_EDGE:
            continue
        source = str(edge.get("source_file") or "")
        target = str(edge.get("target_file") or "")
        edges.append(f"{source}->{relationship}->{target}")
    return edges


def score_code_dependency_case(
    case: Mapping[str, object],
    *,
    predicted_retrieval: Iterable[str] | None = None,
    predicted_dependencies: Iterable[str] | None = None,
    predicted_impact: Iterable[str] | None = None,
) -> dict[str, object]:
    """Score one case on the three independent methodology dimensions.

    Args:
        case (Mapping[str, object]): Ground Truth case.
        predicted_retrieval (Iterable[str] | None): Predicted retrieved files.
            Keyword-only.
        predicted_dependencies (Iterable[str] | None): Predicted dependency
            edges. Keyword-only.
        predicted_impact (Iterable[str] | None): Predicted impacted entities.
            Keyword-only.

    Returns:
        dict[str, object]: Per-dimension scores.
    """
    applicability = str(case.get("applicability") or "APPLICABLE")
    excluded = case.get("acceptance_scoring_included") is False
    if excluded or case.get("applicability_status") == UNCONFIRMED_APPLICABILITY:
        reason = EXCLUDED_FROM_ACCEPTANCE if excluded else UNKNOWN_IMPACT_STATUS
        predictions = {
            "retrieval": predicted_retrieval,
            "dependency_accuracy": predicted_dependencies,
            "end_to_end_impact": predicted_impact,
        }
        return {
            name: {
                **score_set_overlap([], [], applicability=NOT_APPLICABLE_STATUS),
                "reason": reason,
                "unknown_abstained": sorted(_as_set(predictions[name])),
                "unknown_is_not_true_negative": True,
            }
            for name in SCORING_DIMENSIONS
        }
    unknown_block = case.get("unknown_impacts")
    unknown: set[str] = set()
    unknown_scopes: set[str] = set()
    if isinstance(unknown_block, Mapping):
        unknown = _as_set(unknown_block.get("entities") or [])
        unknown_scopes = _as_set(unknown_block.get("scopes") or [])
    predicted = _as_set(predicted_impact)
    gold = impact_gold_entities(case)
    possible = possible_impact_entities(case)
    if "tests" in unknown_scopes:
        labeled = set(gold) | set(possible) | _block_entities(case, "supporting_evidence")
        unknown |= {item for item in predicted if _TEST_ID.match(item) and item not in labeled}
    possible_block = case.get("possible_impact")
    possible_files = (
        _as_set(possible_block.get("files") or []) if isinstance(possible_block, Mapping) else set()
    )
    retrieval_gold = retrieval_gold_files(case)
    retrieval = score_set_overlap(
        predicted_retrieval,
        retrieval_gold,
        unknown=unknown,
        possible=possible_files - set(retrieval_gold),
        applicability=applicability,
    )
    if retrieval["scored"] and not retrieval_gold:
        retrieval = {
            **retrieval,
            "scored": False,
            "reason": "empty_gold",
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "true_negative": 0,
            "unknown_abstained": sorted(_as_set(predicted_retrieval)),
            "unknown_is_not_true_negative": True,
        }
    impact = score_set_overlap(
        predicted,
        gold,
        unknown=unknown,
        possible=possible,
        applicability=applicability,
    )
    if impact["scored"] and "impact" in unknown_scopes:
        impact = {
            **impact,
            "scored": False,
            "reason": UNKNOWN_IMPACT_STATUS,
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "unknown_abstained": sorted(unknown | predicted),
        }
    return {
        "retrieval": retrieval,
        "dependency_accuracy": score_set_overlap(
            predicted_dependencies,
            dependency_gold_edges(case),
            applicability=applicability,
        ),
        "end_to_end_impact": impact,
    }
