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
        "expected_impacted_tests",
        "expected_breaking",
        "expected_change_classification",
        "expected_changed_endpoint_or_schema",
        "expected_classes",
        "expected_functions",
        "expected_tests",
        "expected_impacts",
        "expected_dependencies",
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
        "ground_truth",
        "gold",
        "gold_labels",
        "labels",
        "no_impact",
        "outcome_evidence_refs",
        "expected_impact",
        "supporting_evidence",
        "verified_dependencies",
        "unrelated_evidence",
        "observed_changes",
        "method_exposures",
        "unknown_impacts",
        "methodology_pilot",
        "label_provenance",
        "required_impact",
        "possible_impact",
        "previous_proposed_labels",
        "review_preparation",
        "review_audit_history",
        "test_coverage_review",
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
    "code_dependencies/v2": frozenset(
        {
            "case_id",
            "dataset_id",
            "dataset_sha256",
            "dataset_version",
            "query",
            "query_ref",
            "source_id",
            "source_type",
            "split",
            "temporal_label",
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
    "change_impact/v2": frozenset(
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
    "api_contract/v2": frozenset(
        {
            "case_id",
            "contract_identity",
            "revision_kind",
            "historical_revision_pair",
            "requires_git_repository",
            "baseline_spec",
            "candidate_spec",
            "candidate_ref",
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
    "api_downstream_impact/v2": frozenset(
        {"case_id", "api_case_id", "api_group", "dataset_refs"}
    ),
}

WORKLOAD_STRING_LIST_FIELDS: dict[str, frozenset[str]] = {
    "test_design": frozenset({"source_ids"}),
    "judge_calibration": frozenset({"source_ids", "target_metrics", "attachment_refs"}),
    "change_impact": frozenset({"core_dimensions"}),
    "change_impact/v2": frozenset({"core_dimensions"}),
    "api_downstream_impact": frozenset({"dataset_refs"}),
    "api_downstream_impact/v2": frozenset({"dataset_refs"}),
}

PLANNING_SNAPSHOT_FIELDS = frozenset(
    {
        "evidence_cutoff_at",
        "planning_revision_id",
        "content_hash",
        "revision_at",
        "snapshot_origin",
    }
)
ALLOWED_SNAPSHOT_ORIGINS = frozenset({"historical_revision", "current_content"})
ALLOWED_EVALUATION_MODES = frozenset({"exploratory", "acceptance"})

OPAQUE_ID_WORKLOADS = frozenset(
    {
        "api_contract",
        "api_contract/v2",
        "api_downstream_impact",
        "api_downstream_impact/v2",
    }
)


def workload_id_for(package_dir: Path) -> str:
    """Return the prediction-schema key for a package directory.

    Args:
        package_dir (Path): Benchmark package directory.

    Returns:
        str: Workload identifier used by ``WORKLOAD_ALLOWED_FIELDS``.
    """
    if package_dir.parent.name == "rag" and package_dir.name == "shopnova_599":
        return "rag/shopnova_599"
    if package_dir.name == "v2" and package_dir.parent.name in {
        "code_dependencies",
        "change_impact",
        "api_contract",
        "api_downstream_impact",
    }:
        return f"{package_dir.parent.name}/v2"
    return package_dir.name


def _is_gold_key(key: str) -> bool:
    lowered = key.lower()
    return lowered in GOLD_LABEL_KEYS or lowered.startswith("expected_")


def _assert_no_gold_labels(
    value: Any, *, package_name: str, case_id: str
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            name = str(key)
            if _is_gold_key(name):
                raise PackageValidationError(
                    f"{package_name}:{case_id} leaks {[name]}"
                )
            _assert_no_gold_labels(
                child, package_name=package_name, case_id=case_id
            )
        return
    if isinstance(value, list):
        for child in value:
            _assert_no_gold_labels(
                child, package_name=package_name, case_id=case_id
            )


def _is_primitive(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _assert_primitive_list(
    value: Any, *, package_name: str, case_id: str, field: str
) -> None:
    if not isinstance(value, list):
        raise PackageValidationError(
            f"{package_name}:{case_id} nested field {field} must be a list"
        )
    for item in value:
        if not _is_primitive(item) or item is None:
            raise PackageValidationError(
                f"{package_name}:{case_id} nested {field} contains unauthorized "
                "or unknown values"
            )


def _assert_planning_snapshot(
    value: Any,
    *,
    package_name: str,
    case_id: str,
    evaluation_mode: str,
) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise PackageValidationError(
            f"{package_name}:{case_id} planning_snapshot must be an object or null"
        )
    extra = sorted(set(value) - PLANNING_SNAPSHOT_FIELDS)
    if extra:
        raise PackageValidationError(
            f"{package_name}:{case_id} planning_snapshot nested fields not "
            f"allowed {extra}"
        )
    for key, child in value.items():
        if not _is_primitive(child) or child is None:
            raise PackageValidationError(
                f"{package_name}:{case_id} planning_snapshot.{key} is nested "
                "or unknown"
            )
    origin = str(value.get("snapshot_origin") or "").strip()
    if origin not in ALLOWED_SNAPSHOT_ORIGINS:
        raise PackageValidationError(
            f"{package_name}:{case_id} snapshot_origin must be historical_revision "
            "or current_content"
        )
    if evaluation_mode == "acceptance" and origin != "historical_revision":
        raise PackageValidationError(
            f"{package_name}:{case_id} acceptance requires a historical_revision "
            "planning snapshot"
        )


def _assert_nested_schema(
    record: dict[str, Any],
    *,
    workload: str,
    package_name: str,
    case_id: str,
    evaluation_mode: str,
) -> None:
    list_fields = WORKLOAD_STRING_LIST_FIELDS.get(workload, frozenset())
    for field, value in record.items():
        if field in list_fields:
            _assert_primitive_list(
                value, package_name=package_name, case_id=case_id, field=field
            )
            continue
        if workload in {"change_impact", "change_impact/v2"} and field == "planning_snapshot":
            _assert_planning_snapshot(
                value,
                package_name=package_name,
                case_id=case_id,
                evaluation_mode=evaluation_mode,
            )
            continue
        if not _is_primitive(value):
            raise PackageValidationError(
                f"{package_name}:{case_id} nested field {field} is not allowed"
            )


def assert_prediction_record_safe(
    record: dict[str, Any],
    *,
    workload: str,
    package_name: str,
    evaluation_mode: str = "acceptance",
) -> None:
    """Fail closed on nested gold labels or fields outside the workload schema.

    Args:
        record (dict[str, Any]): Prediction case object.
        workload (str): Workload schema key.
        package_name (str): Package name for error messages.
        evaluation_mode (str): ``acceptance`` or ``exploratory``. Defaults to
            ``acceptance`` so current-content snapshots fail closed.

    Raises:
        PackageValidationError: If labels leak, unknown fields are present, or
            the snapshot origin is invalid for the evaluation mode.
    """
    if evaluation_mode not in ALLOWED_EVALUATION_MODES:
        raise PackageValidationError(
            f"{package_name} unknown evaluation_mode {evaluation_mode!r}"
        )
    allowed = WORKLOAD_ALLOWED_FIELDS.get(workload)
    if allowed is None:
        raise PackageValidationError(f"{package_name} has no prediction input schema")
    case_id = _record_id(record)
    _assert_no_gold_labels(record, package_name=package_name, case_id=case_id)
    extra = sorted(set(record) - allowed)
    if extra:
        raise PackageValidationError(
            f"{package_name}:{case_id} fields not in allowlist {extra}"
        )
    _assert_nested_schema(
        record,
        workload=workload,
        package_name=package_name,
        case_id=case_id,
        evaluation_mode=evaluation_mode,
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
