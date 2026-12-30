"""Competitive & market intelligence contracts for #734 Config F (F1–F14).

Documented claims stay separate from experimentally measured benchmark results.
Missing documentation must never be auto-classified as VERIFIED_UNSUPPORTED.
Never invent pricing, customers, missing features, or measured scores.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


COMPETITOR_SUBCONFIGS = tuple(f"F{i}" for i in range(1, 14))

COMPETITOR_META = {
    "F1": {
        "name": "Atlassian Jira Planner / Rovo / Teamwork Graph",
        "priority": "P0",
        "official_url": "https://www.atlassian.com/software/rovo",
    },
    "F2": {
        "name": "Optic",
        "priority": "P0",
        "official_url": "https://github.com/opticdev/optic/wiki",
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
        "official_url": "https://docs.tricentis.com/all/manuals/sealights.htm",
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
    "F11": {
        "name": "CAST Imaging",
        "priority": "P0",
        "official_url": "https://www.castsoftware.com/imaging/capabilities",
    },
    "F12": {
        "name": "Xray AI Hub",
        "priority": "P0",
        "official_url": "https://www.getxray.app/xrays-ai-capabilities/",
    },
    "F13": {
        "name": "SonarQube",
        "priority": "P1",
        "official_url": "https://www.sonarsource.com/products/sonarqube/",
    },
    "F14": {
        "name": "Graphify Commercial Platform",
        "priority": "P1",
        "official_url": "https://docs.graphify.com/platform/quickstart",
    },
}

FEATURE_MATRIX_COMPETITORS = COMPETITOR_SUBCONFIGS + ("F14",)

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

ALLOWED_OPPORTUNITY_CLASSES = frozenset(
    {
        "EVIDENCE_BACKED_OPPORTUNITY",
        "PROMISING_HYPOTHESIS",
        "CROWDED_MARKET",
        "INSUFFICIENT_EVIDENCE",
        "REASSESS",
    }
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

ALLOWED_PRESENCE_STATUSES = frozenset(
    {
        "VERIFIED_CUSTOMERS",
        "VERIFIED_OFFICE_OR_PARTNER",
        "VERIFIED_MARKETPLACE_ONLY",
        "UNKNOWN",
        "NOT_APPLICABLE",
    }
)

ALLOWED_PAID_USAGE = frozenset({"confirmed", "unconfirmed", "unknown"})

ALLOWED_PRICE_TIERS = frozenset(
    {
        "published_list",
        "verified_customer_spend",
        "unconfirmed_third_party_estimate",
        "quote_only",
        "unknown",
        "not_applicable",
    }
)

MARKET_REGIONS = (
    "germany",
    "eu",
    "egypt",
    "saudi_arabia",
    "uae",
    "other_gcc",
    "other_mena",
)


class CompetitorMatrixError(ValueError):
    """Raised when competitor matrix or market-entry payloads are invalid."""


ALLOWED_EVIDENCE_ROW_KEYS = frozenset(
    {
        "capability",
        "status",
        "source_url",
        "product_version_or_verification_date",
        "evidence_description",
        "evidence_type",
        "verification_limitations",
        "publication_date",
    }
)


def validate_competitor_evidence_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate one competitor capability evidence cell."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("evidence row must be an object")

    unknown_keys = sorted(set(raw) - ALLOWED_EVIDENCE_ROW_KEYS)
    if unknown_keys:
        raise CompetitorMatrixError(
            f"unknown evidence row keys: {unknown_keys}"
        )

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

    if evidence_type == "hands_on_execution" and status == "UNKNOWN":
        raise CompetitorMatrixError(
            "hands_on_execution evidence cannot remain UNKNOWN without notes "
            "clarifying inconclusive outcome"
        )

    out = {
        "capability": capability or None,
        "status": status,
        "source_url": source_url.strip(),
        "product_version_or_verification_date": ver.strip(),
        "evidence_description": desc.strip(),
        "evidence_type": evidence_type,
        "verification_limitations": limitations.strip(),
    }
    pub = raw.get("publication_date")
    if pub is not None:
        if not isinstance(pub, str):
            raise CompetitorMatrixError("publication_date must be a string")
        out["publication_date"] = pub.strip()
    return out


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

    expected_competitors = list(FEATURE_MATRIX_COMPETITORS)

    missing_competitors = [
        c for c in expected_competitors if c not in competitors
    ]
    if missing_competitors:
        raise CompetitorMatrixError(
            f"missing competitors: {missing_competitors}"
        )

    out_competitors: dict[str, Any] = {}
    for config_id in expected_competitors:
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
    for config_id in expected_competitors:
        status = execution_status.get(config_id)
        if status is None:
            raise CompetitorMatrixError(
                f"execution_status missing {config_id}"
            )
        if not isinstance(status, str):
            raise CompetitorMatrixError(
                f"execution_status.{config_id} must be a string"
            )
        status_s = status.strip()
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
        "unknown_coverage": raw.get("unknown_coverage"),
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


def validate_market_presence_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate geographic market presence matrix."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("market presence matrix must be an object")
    verification_date = raw.get("verification_date")
    if not isinstance(verification_date, str) or not verification_date.strip():
        raise CompetitorMatrixError("verification_date is required")
    competitors = raw.get("competitors")
    if not isinstance(competitors, dict):
        raise CompetitorMatrixError("competitors must be an object")
    missing = [c for c in COMPETITOR_SUBCONFIGS if c not in competitors]
    if missing:
        raise CompetitorMatrixError(f"missing competitors: {missing}")
    for config_id in COMPETITOR_SUBCONFIGS:
        entry = competitors[config_id]
        if not isinstance(entry, dict):
            raise CompetitorMatrixError(f"{config_id} must be an object")
        regions = entry.get("regions")
        if not isinstance(regions, dict):
            raise CompetitorMatrixError(f"{config_id}.regions must be an object")
        for region in MARKET_REGIONS:
            cell = regions.get(region)
            if not isinstance(cell, dict):
                raise CompetitorMatrixError(
                    f"{config_id}.regions.{region} must be an object"
                )
            status = str(cell.get("status", "")).strip()
            if status not in ALLOWED_PRESENCE_STATUSES:
                raise CompetitorMatrixError(
                    f"{config_id}.{region}.status invalid: {status!r}"
                )
            src = cell.get("source_url")
            if not isinstance(src, str) or not src.startswith(("http://", "https://")):
                raise CompetitorMatrixError(
                    f"{config_id}.{region}.source_url required"
                )
            notes = cell.get("notes")
            if not isinstance(notes, str) or not notes.strip():
                raise CompetitorMatrixError(f"{config_id}.{region}.notes required")
    return raw


def validate_customer_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate named customer intelligence rows."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("customer matrix must be an object")
    if not isinstance(raw.get("verification_date"), str):
        raise CompetitorMatrixError("verification_date is required")
    customers = raw.get("customers")
    if not isinstance(customers, list):
        raise CompetitorMatrixError("customers must be a list")
    required = (
        "company",
        "country",
        "industry",
        "competitor",
        "use_case",
        "business_outcome",
        "paid_usage",
        "source_url",
        "kernector_opportunity",
    )
    for idx, row in enumerate(customers):
        if not isinstance(row, dict):
            raise CompetitorMatrixError(f"customers[{idx}] must be an object")
        missing = [f for f in required if f not in row]
        if missing:
            raise CompetitorMatrixError(f"customers[{idx}] missing: {missing}")
        if row["competitor"] not in COMPETITOR_SUBCONFIGS and row["competitor"] != "G":
            raise CompetitorMatrixError(
                f"customers[{idx}].competitor must be F1–F13 or G"
            )
        if row["paid_usage"] not in ALLOWED_PAID_USAGE:
            raise CompetitorMatrixError(
                f"customers[{idx}].paid_usage invalid: {row['paid_usage']!r}"
            )
        src = row["source_url"]
        if not isinstance(src, str) or not src.startswith(("http://", "https://")):
            raise CompetitorMatrixError(f"customers[{idx}].source_url invalid")
    return raw


def validate_pricing_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate pricing and licensing matrix."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("pricing matrix must be an object")
    if not isinstance(raw.get("verification_date"), str):
        raise CompetitorMatrixError("verification_date is required")
    competitors = raw.get("competitors")
    if not isinstance(competitors, dict):
        raise CompetitorMatrixError("competitors must be an object")
    missing = [c for c in COMPETITOR_SUBCONFIGS if c not in competitors]
    if missing:
        raise CompetitorMatrixError(f"missing competitors: {missing}")
    for config_id in COMPETITOR_SUBCONFIGS:
        entry = competitors[config_id]
        if not isinstance(entry, dict):
            raise CompetitorMatrixError(f"{config_id} must be an object")
        tier = str(entry.get("pricing_evidence_tier", "")).strip()
        if tier not in ALLOWED_PRICE_TIERS:
            raise CompetitorMatrixError(
                f"{config_id}.pricing_evidence_tier invalid: {tier!r}"
            )
        src = entry.get("source_url")
        if not isinstance(src, str) or not src.startswith(("http://", "https://")):
            raise CompetitorMatrixError(f"{config_id}.source_url required")
        notes = entry.get("notes")
        if not isinstance(notes, str) or not notes.strip():
            raise CompetitorMatrixError(f"{config_id}.notes required")
    return raw


def validate_adoption_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate adoption / distribution friction matrix."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("adoption matrix must be an object")
    if not isinstance(raw.get("verification_date"), str):
        raise CompetitorMatrixError("verification_date is required")
    competitors = raw.get("competitors")
    if not isinstance(competitors, dict):
        raise CompetitorMatrixError("competitors must be an object")
    dims = (
        "onboarding",
        "integration_effort",
        "manual_traceability",
        "deployment",
        "workflow_integration",
        "switching_costs",
        "marketplace",
        "sales_model",
        "regional_distribution",
        "maintenance",
        "security",
    )
    missing = [c for c in COMPETITOR_SUBCONFIGS if c not in competitors]
    if missing:
        raise CompetitorMatrixError(f"missing competitors: {missing}")
    for config_id in COMPETITOR_SUBCONFIGS:
        entry = competitors[config_id]
        if not isinstance(entry, dict):
            raise CompetitorMatrixError(f"{config_id} must be an object")
        for dim in dims:
            cell = entry.get(dim)
            if not isinstance(cell, dict):
                raise CompetitorMatrixError(f"{config_id}.{dim} must be an object")
            status = str(cell.get("status", "")).strip()
            if status not in ALLOWED_COMPETITOR_STATUSES:
                raise CompetitorMatrixError(
                    f"{config_id}.{dim}.status invalid: {status!r}"
                )
            src = cell.get("source_url")
            if not isinstance(src, str) or not src.startswith(("http://", "https://")):
                raise CompetitorMatrixError(f"{config_id}.{dim}.source_url required")
            notes = cell.get("notes")
            if not isinstance(notes, str) or not notes.strip():
                raise CompetitorMatrixError(f"{config_id}.{dim}.notes required")
            if "measured" not in cell:
                raise CompetitorMatrixError(
                    f"{config_id}.{dim}.measured required (bool)"
                )
    return raw


def validate_market_entry_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate opportunity classification matrix (no WTP claims)."""
    if not isinstance(raw, dict):
        raise CompetitorMatrixError("market entry matrix must be an object")
    disclaimer = raw.get("disclaimer")
    if not isinstance(disclaimer, str) or "725" not in disclaimer:
        raise CompetitorMatrixError(
            "disclaimer must reference #725/#343 willingness-to-pay separation"
        )
    opportunities = raw.get("opportunities")
    if not isinstance(opportunities, list) or not opportunities:
        raise CompetitorMatrixError("opportunities must be a non-empty list")
    required = (
        "id",
        "title",
        "existing_competitors",
        "verified_competitor_coverage",
        "verified_differentiation",
        "target_customer_segment",
        "evidence_of_customer_spending",
        "adoption_friction",
        "switching_costs",
        "distribution_channels",
        "implementation_readiness",
        "required_product_improvements",
        "remaining_validation",
        "opportunity_class",
        "customer_willingness_to_pay",
    )
    for idx, row in enumerate(opportunities):
        if not isinstance(row, dict):
            raise CompetitorMatrixError(f"opportunities[{idx}] must be an object")
        missing = [f for f in required if f not in row]
        if missing:
            raise CompetitorMatrixError(f"opportunities[{idx}] missing: {missing}")
        oc = str(row["opportunity_class"]).strip()
        if oc not in ALLOWED_OPPORTUNITY_CLASSES:
            raise CompetitorMatrixError(
                f"opportunities[{idx}].opportunity_class invalid: {oc!r}"
            )
        wtp = str(row["customer_willingness_to_pay"]).strip()
        if wtp not in {"deferred_to_725_343", "not_validated"}:
            raise CompetitorMatrixError(
                f"opportunities[{idx}].customer_willingness_to_pay must defer "
                "to #725/#343"
            )
        if not isinstance(row["existing_competitors"], list):
            raise CompetitorMatrixError(
                f"opportunities[{idx}].existing_competitors must be a list"
            )
    return raw


def validate_distribution_matrix(raw: dict[str, Any]) -> dict[str, Any]:
    """Alias structure: distribution lives alongside adoption; validate shared shape."""
    return validate_adoption_matrix(raw)
