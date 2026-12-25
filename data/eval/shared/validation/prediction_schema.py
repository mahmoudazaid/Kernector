"""Workload-specific prediction input schemas and recursive gold-label checks."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from shared.validation.lifecycle import PackageValidationError


def _record_id(record: dict[str, Any]) -> str:
    for key in ("case_id", "pair_id", "id"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "<unknown>"


GOLD_LABEL_KEYS = frozenset(
    {
        "expected_source_ids",
        "expected_answer_mode",
        "expected_citations",
        "expected_tool_result",
        "reference_answer",
        "required_facts",
        "acceptable_inferences",
        "unsupported_claims",
        "expected_outcome",
        "expected_human_labels",
        "human_label_rationale",
        "expected_files",
        "expected_impacted_source_files",
        "expected_impacted_work_items",
        "expected_breaking",
        "expected_change_classification",
        "expected_changed_endpoint_or_schema",
        "expected_classes",
        "expected_functions",
        "expected_tests",
        "independent_findings",
        "hit_count",
        "hooks_retrieved",
        "retrieved_expected_hits",
        "direct_dependencies",
        "transitive_dependencies",
        "cross_repository_dependencies",
        "relationship_types",
        "impacts",
        "required_expected_outcomes",
        "claimed_downstream_impact",
        "downstream_impact",
        "class_function_status",
    }
)

WORKLOAD_ALLOWED_FIELDS: dict[str, frozenset[str]] = {
    "rag": frozenset({"id", "case_class", "kind", "query", "k", "slice"}),
    "rag/shopnova_599": frozenset({"case_id", "category", "query"}),
    "shopnova_599": frozenset({"case_id", "category", "query"}),
    "test_design": frozenset({"case_id", "category", "query", "source_ids"}),
    "judge_calibration": frozenset(
        {
            "case_id",
            "task",
            "source_ids",
            "query",
            "reference_context",
            "candidate_output",
            "target_metrics",
            "attachment_refs",
            "evidence_note",
            "reference_case_id",
            "comparison_group",
            "robustness_tag",
        }
    ),
    "code_dependencies": frozenset(
        {
            "case_id",
            "dataset_id",
            "dataset_sha256",
            "dataset_version",
            "query_ref",
            "source_id",
            "source_type",
            "split",
        }
    ),
    "change_impact": frozenset(
        {
            "case_id",
            "core_dimensions",
            "dataset_id",
            "dataset_sha256",
            "dataset_version",
            "evidence_cutoff_at",
            "planning_snapshot",
            "source_id",
            "source_type",
            "split",
            "team_scope",
        }
    ),
    "api_contract": frozenset(
        {
            "case_id",
            "contract_identity",
            "revision_kind",
            "historical_revision_pair",
            "requires_git_repository",
            "baseline_spec",
            "candidate_spec",
            "baseline_sha256",
            "candidate_sha256",
            "baseline_commit",
            "candidate_commit",
            "dataset_id",
            "dataset_version",
            "original_sha256",
            "candidate_spec_committed",
            "private_bodies_gitignored",
        }
    ),
    "api_downstream_impact": frozenset(
        {"case_id", "api_case_id", "api_group", "dataset_refs"}
    ),
}

OPAQUE_ID_WORKLOADS = frozenset({"api_contract", "api_downstream_impact"})


def workload_id_for(package_dir: Path) -> str:
    """Return the prediction-schema key for a package directory.

    Args:
        package_dir (Path): Benchmark package directory.

    Returns:
        str: Workload identifier used by ``WORKLOAD_ALLOWED_FIELDS``.
    """
    if package_dir.parent.name == "rag" and package_dir.name == "shopnova_599":
        return "rag/shopnova_599"
    return package_dir.name


def _walk_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            found.add(str(key))
            found.update(_walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_walk_keys(child))
    return found


def assert_prediction_record_safe(
    record: dict[str, Any], *, workload: str, package_name: str
) -> None:
    """Fail closed on nested gold labels or fields outside the workload schema.

    Args:
        record (dict[str, Any]): Prediction case object.
        workload (str): Workload schema key.
        package_name (str): Package name for error messages.

    Raises:
        PackageValidationError: If labels leak or unknown fields are present.
    """
    allowed = WORKLOAD_ALLOWED_FIELDS.get(workload)
    if allowed is None:
        raise PackageValidationError(f"{package_name} has no prediction input schema")
    extra = sorted(set(record) - allowed)
    leaked = sorted(GOLD_LABEL_KEYS.intersection(_walk_keys(record)))
    if leaked:
        raise PackageValidationError(
            f"{package_name}:{_record_id(record)} leaks {leaked}"
        )
    if extra:
        raise PackageValidationError(
            f"{package_name}:{_record_id(record)} fields not in allowlist {extra}"
        )


def opaque_prediction_id(case_id: str) -> str:
    """Return a stable opaque identifier that does not encode mutation intent.

    Args:
        case_id (str): Stored case identifier.

    Returns:
        str: Hex digest used as ``prediction_id``.
    """
    return hashlib.sha256(f"prediction:{case_id}".encode("utf-8")).hexdigest()


def project_prediction_record(record: dict[str, Any], *, workload: str) -> dict[str, Any]:
    """Return the adapter-facing prediction record.

    Mutation and scenario identifiers that reveal expected answers are replaced
    with an opaque ``prediction_id``.

    Args:
        record (dict[str, Any]): Validated stored case.
        workload (str): Workload schema key.

    Returns:
        dict[str, Any]: Model-facing prediction input.
    """
    projected = dict(record)
    if workload in OPAQUE_ID_WORKLOADS:
        case_id = _record_id(record)
        projected.pop("case_id", None)
        projected.pop("api_case_id", None)
        projected["prediction_id"] = opaque_prediction_id(case_id)
    return projected
