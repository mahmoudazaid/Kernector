"""Competitive feature matrix and market-entry contracts for #734 Config F.

Documented claims stay separate from experimentally measured benchmark results.
Missing documentation must never be auto-classified as VERIFIED_UNSUPPORTED.
Never invent pricing, customers, missing features, or measured scores.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


COMPETITOR_SUBCONFIGS = tuple(f"F{i}" for i in range(1, 11))

COMPETITOR_META = {
    "F1": {
        "name": "Atlassian Jira Planner / Rovo / Teamwork Graph",
        "priority": "P0",
        "official_url": "https://www.atlassian.com/software/rovo",
    },
    "F2": {
        "name": "Optic",
        "priority": "P0",
        "official_url": "https://www.useoptic.com/docs",
    },
    "F3": {
        "name": "itemis ANALYZE",
        "priority": "P0",
        "official_url": "https://www.itemis.com/en/products/itemis-analyze/",
    },
    "F4": {
        "name": "Teamscale",
        "priority": "P0",
        "official_url": "https://teamscale.com/",
    },
    "F5": {
        "name": "PactFlow",
        "priority": "P0",
        "official_url": "https://pactflow.io/",
    },
    "F6": {
        "name": "Bump.sh",
        "priority": "P1",
        "official_url": "https://bump.sh/",
    },
    "F7": {
        "name": "CodeScene",
        "priority": "P1",
        "official_url": "https://codescene.com/",
    },
    "F8": {
        "name": "Tricentis SeaLights",
        "priority": "P1",
        "official_url": "https://www.tricentis.com/",
    },
    "F9": {
        "name": "Sourcegraph",
        "priority": "P1",
        "official_url": "https://sourcegraph.com/",
    },
    "F10": {
        "name": "Atlas",
        "priority": "P2",
        "official_url": "https://atlasgo.io/",
    },
}

COMPETITOR_CAPABILITY_KEYS = (
    "planning_time_change_impact",
    "business_requirement_conflict_detection",
    "superseded_requirements_detection",
    "cross_source_evidence_discovery",
    "automatic_requirements_traceability",
    "cross_repository_dependency_analysis",
    "cross_team_producer_consumer_impact",
    "api_field_level_breaking_change_detection",
    "hypothetical_changes_without_two_revisions",
    "consumer_code_and_sdk_impact",
    "automated_and_manual_test_impact",
    "jira_xray_integration",
    "database_schema_change_impact",
    "proactive_jira_warnings",
    "evidence_provenance_and_freshness",
    "explicit_uncertainty_and_abstention",
    "mcp_and_external_ai_interoperability",
    "self_hosted_deployment",
    "byok_and_local_models",
    "authorization_and_data_isolation",
    "vendor_independence",
    "onboarding_effort",
    "pricing_and_tco",
)

ALLOWED_COMPETITOR_STATUSES = frozenset(
    {
        "VERIFIED_SUPPORTED",
        "VERIFIED_PARTIAL",
        "VERIFIED_UNSUPPORTED",
        "UNKNOWN",
        "NOT_APPLICABLE",
    }
)

ALLOWED_KERNECTOR_STATUSES = frozenset(
    {"IMPLEMENTED", "PLANNED", "EXPERIMENTAL"}
)

ALLOWED_EVIDENCE_TYPES = frozenset(
    {
        "documentation",
        "hands_on_execution",
        "vendor_demonstration",
        "customer_case_study",
    }
)

ALLOWED_MARKET_ACTIONS = frozenset(
    {"RETAIN", "IMPROVE", "INTEGRATE", "DEFER", "REASSESS"}
)

ALLOWED_EXECUTION_STATUS = frozenset(
    {
        "documentation_only",
        "blocked_no_access",
        "hands_on_pending",
        "inconclusive",
        "not_applicable_future",
    }
)


class CompetitorMatrixError(ValueError):
    """Raised when competitor matrix or market-entry payloads are invalid."""


def validate_competitor_evidence_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate one competitor capability evidence cell."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("evidence row must be an object")

    capability = str(raw.get("capability", "")).strip()
    if capability and capability not in COMPETITOR_CAPABILITY_KEYS:
        raise CompetitorMatrixError(f"unknown capability: {capability!r}")

    status = str(raw.get("status", "")).strip()
    if status not in ALLOWED_COMPETITOR_STATUSES:
        raise CompetitorMatrixError(
            f"status must be one of {sorted(ALLOWED_COMPETITOR_STATUSES)}; "
            f"got {status!r}"
        )

    source_url = raw.get("source_url")
    if not isinstance(source_url, str) or not source_url.strip():
        raise CompetitorMatrixError("source_url is required")
    if not source_url.startswith(("http://", "https://")):
        raise CompetitorMatrixError("source_url must be an http(s) URL")

    ver = raw.get("product_version_or_verification_date")
    if not isinstance(ver, str) or not ver.strip():
        raise CompetitorMatrixError(
            "product_version_or_verification_date is required"
        )

    desc = raw.get("evidence_description")
    if not isinstance(desc, str) or not desc.strip():
        raise CompetitorMatrixError("evidence_description is required")

    evidence_type = str(raw.get("evidence_type", "")).strip()
    if evidence_type not in ALLOWED_EVIDENCE_TYPES:
        raise CompetitorMatrixError(
            f"evidence_type must be one of {sorted(ALLOWED_EVIDENCE_TYPES)}"
        )

    limitations = raw.get("verification_limitations")
    if not isinstance(limitations, str) or not limitations.strip():
        raise CompetitorMatrixError("verification_limitations is required")

    # Guardrail: do not invent measured experimental results in doc cells.
    if evidence_type == "hands_on_execution" and status == "UNKNOWN":
        raise CompetitorMatrixError(
            "hands_on_execution evidence cannot remain UNKNOWN without notes "
            "clarifying inconclusive outcome"
        )

    return {
        "capability": capability or None,
        "status": status,
        "source_url": source_url.strip(),
        "product_version_or_verification_date": ver.strip(),
        "evidence_description": desc.strip(),
        "evidence_type": evidence_type,
        "verification_limitations": limitations.strip(),
    }


def _validate_capability_cell(
    *,
    config_id: str,
    capability: str,
    cell: Any,
) -> dict[str, Any]:
    if not isinstance(cell, dict):
        raise CompetitorMatrixError(
            f"{config_id}.{capability} must be an object"
        )
    payload = dict(cell)
    payload.setdefault("capability", capability)
    return validate_competitor_evidence_row(payload)


def validate_feature_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate the full competitive feature matrix document."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("feature matrix must be an object")

    verification_date = raw.get("verification_date")
    if not isinstance(verification_date, str) or not verification_date.strip():
        raise CompetitorMatrixError("verification_date is required")

    measured = raw.get("measured_benchmark_results", "not_executed")
    if measured not in (None, {}, "not_executed"):
        if not isinstance(measured, dict):
            raise CompetitorMatrixError(
                "measured_benchmark_results must be not_executed, empty, or object"
            )

    competitors = raw.get("competitors")
    if not isinstance(competitors, dict):
        raise CompetitorMatrixError("competitors must be an object")

    missing_competitors = [
        c for c in COMPETITOR_SUBCONFIGS if c not in competitors
    ]
    if missing_competitors:
        raise CompetitorMatrixError(
            f"missing competitors: {missing_competitors}"
        )

    out_competitors: dict[str, Any] = {}
    for config_id in COMPETITOR_SUBCONFIGS:
        entry = competitors[config_id]
        if not isinstance(entry, dict):
            raise CompetitorMatrixError(f"{config_id} must be an object")
        meta = COMPETITOR_META[config_id]
        name = entry.get("name", meta["name"])
        priority = entry.get("priority", meta["priority"])
        caps = entry.get("capabilities")
        if not isinstance(caps, dict):
            raise CompetitorMatrixError(
                f"{config_id}.capabilities must be an object"
            )
        missing_caps = [k for k in COMPETITOR_CAPABILITY_KEYS if k not in caps]
        if missing_caps:
            raise CompetitorMatrixError(
                f"{config_id} missing capabilities: {missing_caps}"
            )
        validated_caps = {
            key: _validate_capability_cell(
                config_id=config_id, capability=key, cell=caps[key]
            )
            for key in COMPETITOR_CAPABILITY_KEYS
        }
        out_competitors[config_id] = {
            "name": name,
            "priority": priority,
            "official_url": entry.get("official_url", meta["official_url"]),
            "capabilities": validated_caps,
        }

    kernector = raw.get("kernector")
    if not isinstance(kernector, dict):
        raise CompetitorMatrixError("kernector must be an object")
    missing_k = [k for k in COMPETITOR_CAPABILITY_KEYS if k not in kernector]
    if missing_k:
        raise CompetitorMatrixError(f"kernector missing capabilities: {missing_k}")

    out_kernector: dict[str, Any] = {}
    for key in COMPETITOR_CAPABILITY_KEYS:
        cell = kernector[key]
        if not isinstance(cell, dict):
            raise CompetitorMatrixError(f"kernector.{key} must be an object")
        status = str(cell.get("status", "")).strip()
        if status not in ALLOWED_KERNECTOR_STATUSES:
            raise CompetitorMatrixError(
                f"kernector.{key}.status must be one of "
                f"{sorted(ALLOWED_KERNECTOR_STATUSES)}"
            )
        notes = cell.get("notes")
        if notes is not None and not isinstance(notes, str):
            raise CompetitorMatrixError(f"kernector.{key}.notes must be a string")
        out_kernector[key] = {"status": status, "notes": notes}

    execution_status = raw.get("execution_status", {})
    if not isinstance(execution_status, dict):
        raise CompetitorMatrixError("execution_status must be an object")
    out_exec: dict[str, str] = {}
    for config_id in COMPETITOR_SUBCONFIGS:
        status = execution_status.get(config_id)
        if status is None:
            raise CompetitorMatrixError(
                f"execution_status missing {config_id}"
            )
        status_s = str(status).strip()
        if status_s not in ALLOWED_EXECUTION_STATUS:
            raise CompetitorMatrixError(
                f"execution_status.{config_id} must be one of "
                f"{sorted(ALLOWED_EXECUTION_STATUS)}"
            )
        out_exec[config_id] = status_s

    return {
        "verification_date": verification_date.strip(),
        "measured_benchmark_results": measured
        if measured is not None
        else "not_executed",
        "competitors": out_competitors,
        "kernector": out_kernector,
        "execution_status": out_exec,
        "notes": raw.get("notes"),
    }


def load_and_validate_feature_matrix(path: Path) -> dict[str, Any]:
    """Load feature_matrix.json and validate."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_feature_matrix(raw)


def validate_market_entry_recommendations(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate market-entry hypothesis document (not commercial proof)."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("market entry doc must be an object")

    disclaimer = raw.get("disclaimer")
    if not isinstance(disclaimer, str) or "725" not in disclaimer:
        raise CompetitorMatrixError(
            "disclaimer must reference #725/#343 willingness-to-pay separation"
        )

    candidates = raw.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise CompetitorMatrixError("candidates must be a non-empty list")

    required_fields = (
        "id",
        "title",
        "existing_competitors",
        "verified_differentiation",
        "evidence_strength",
        "customer_problem_addressed",
        "implementation_readiness",
        "adoption_friction",
        "remaining_validation_requirements",
        "recommended_action",
        "customer_willingness_to_pay",
    )

    out: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        if not isinstance(cand, dict):
            raise CompetitorMatrixError(f"candidates[{idx}] must be an object")
        missing = [f for f in required_fields if f not in cand]
        if missing:
            raise CompetitorMatrixError(
                f"candidates[{idx}] missing fields: {missing}"
            )
        action = str(cand["recommended_action"]).strip()
        if action not in ALLOWED_MARKET_ACTIONS:
            raise CompetitorMatrixError(
                f"candidates[{idx}].recommended_action must be one of "
                f"{sorted(ALLOWED_MARKET_ACTIONS)}"
            )
        wtp = str(cand["customer_willingness_to_pay"]).strip()
        if wtp not in {"deferred_to_725_343", "not_validated"}:
            raise CompetitorMatrixError(
                f"candidates[{idx}].customer_willingness_to_pay must defer "
                "to #725/#343 (not claim market demand here)"
            )
        if not isinstance(cand["existing_competitors"], list):
            raise CompetitorMatrixError(
                f"candidates[{idx}].existing_competitors must be a list"
            )
        out.append(dict(cand))

    return {
        "disclaimer": disclaimer,
        "candidates": out,
        "verification_date": raw.get("verification_date"),
    }
