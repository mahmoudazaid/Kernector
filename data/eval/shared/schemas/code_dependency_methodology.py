"""Planning-time code-dependency Ground Truth methodology labels.

These categories keep required modification targets, possible modification
targets, supporting evidence, verified relationships, unrelated entities,
missing information, and observed implementation changes distinct.
"""

from __future__ import annotations

from typing import Any, Mapping

LABEL_CATEGORIES = (
    "required_impact",
    "possible_impact",
    "supporting_evidence",
    "verified_dependencies",
    "unrelated_evidence",
    "missing_evidence",
    "observed_changes",
)

IMPACT_LABELS = {
    "required_impact": "REQUIRED_IMPACT",
    "possible_impact": "POSSIBLE_IMPACT",
    "supporting_evidence": "SUPPORTING_EVIDENCE",
}

REVIEW_READINESS = (
    "READY_FOR_APPROVAL",
    "NEEDS_CORRECTIONS",
    "NEEDS_EVIDENCE",
)

REVIEW_BATCH_SIZE = 5

# Owner-reviewed cases keep their original batch positions.
REVIEWED_CASE_ORDER = (
    "SHN-187",
    "SHN-533",
    "SHN-337",
    "SHN-1023",
    "SHN-1025",
    "SHN-1026",
    "SHN-1027",
    "SHN-1031",
    "SHN-1034",
    "SHN-1037",
    "SHN-1038",
    "SHN-1039",
    "SHN-1040",
    "SHN-1041",
    "SHN-1056",
    "SHN-508",
    "SHN-1012",
    "SHN-1013",
    "SHN-1014",
    "SHN-1028",
    "SHN-1042",
    "SHN-1044",
    "SHN-738",
    "SHN-1024",
    "SHN-1030",
    "SHN-1032",
    "SHN-1033",
    "SHN-1036",
    "SHN-1043",
    "SHN-1052",
)

SCORING_DIMENSIONS = (
    "retrieval",
    "dependency_accuracy",
    "end_to_end_impact",
)

EVALUATION_MODES = (
    "current_snapshot_analysis",
    "historical_planning_time",
)

NOT_A_DEPENDENCY_EDGE = frozenset({"whitelisted_method"})

PILOT_CASE_ID = "SHN-187"

UNKNOWN_IMPACT_STATUS = "unknown"
NOT_APPLICABLE_STATUS = "NOT_APPLICABLE"
UNCONFIRMED_APPLICABILITY = "unconfirmed"
UNCONFIRMED_APPLICABILITY_VALUE = "UNCONFIRMED"

TEST_EVIDENCE_ROLE = "test_evidence"
DIAGNOSTIC_ROLE = "diagnostic"
EXCLUDED_CASE_ROLES = (TEST_EVIDENCE_ROLE, DIAGNOSTIC_ROLE)
EXCLUDED_FROM_ACCEPTANCE = "excluded_from_acceptance_scoring"


def category_entities(case: Mapping[str, Any], category: str) -> list[str]:
    """Return entity identifiers recorded under one methodology category.

    Args:
        case (Mapping[str, Any]): Ground Truth case record.
        category (str): One of ``LABEL_CATEGORIES``.

    Returns:
        list[str]: Entity identifiers, or an empty list when absent.
    """
    block = case.get(category)
    if isinstance(block, dict):
        entities = block.get("entities") or []
        return [str(item) for item in entities]
    if isinstance(block, list):
        return [str(item) for item in block]
    return []
