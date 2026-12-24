"""Evaluation-only API compatibility policy ``eval.compat.v2``.

Engine severity is recorded as provenance and is not used as the compatibility
decision. Production ADR 0021 mapping in ``classify.py`` is unchanged.

``eval.compat.v1`` remains historical. ``v2`` maps required request additions
as breaking and deprecation without removal as non-breaking.
"""

from __future__ import annotations

from typing import Any, Iterable

POLICY_VERSION = "eval.compat.v2"
HISTORICAL_POLICY_VERSION = "eval.compat.v1"

_BREAKING_IDS = frozenset(
    {
        "api-path-removed-without-deprecation",
        "api-path-removed-with-deprecation",
        "api-schema-removed",
        "request-parameter-removed",
        "request-property-removed",
        "response-property-removed",
        "request-parameter-became-required",
        "request-property-became-required",
        "new-required-request-parameter",
        "new-required-request-property",
        "response-property-became-optional",
        "api-global-security-added",
        "api-security-requirement-added",
        "api-security-anonymous-access-removed",
        "api-path-removed",
        "endpoint-removed",
        "request-parameter-type-changed",
        "request-property-type-changed",
        "response-property-type-changed",
        "request-parameter-enum-value-removed",
        "request-property-enum-value-removed",
        "response-property-enum-value-removed",
        "response-success-status-removed",
    }
)
_NON_BREAKING_IDS = frozenset(
    {
        "api-path-added",
        "endpoint-added",
        "api-schema-added",
        "request-parameter-added",
        "new-optional-request-parameter",
        "request-property-added",
        "new-optional-request-property",
        "response-property-added",
        "response-optional-property-added",
        "request-property-became-optional",
        "response-property-became-required",
        "api-info-description-changed",
        "api-info-title-changed",
        "endpoint-description-changed",
        "api-description-changed",
        "request-parameter-description-changed",
        "request-property-description-changed",
        "response-property-description-changed",
        "api-version-changed",
        "api-security-component-added",
        "response-non-success-status-added",
        "endpoint-deprecated",
        "response-success-status-added",
    }
)


def classify_change_ids(
    change_ids: Iterable[str],
    *,
    docs_only: bool = False,
    unchanged: bool = False,
) -> dict[str, Any]:
    """Classify compatibility from change identifiers, not engine severity.

    Args:
        change_ids (Iterable[str]): oasdiff or structural change identifiers.
        docs_only (bool): True when independent comparison found documentation-only
            changes.
        unchanged (bool): True when the contracts are structurally unchanged.

    Returns:
        dict[str, Any]: Classification, reason, and policy version.
    """
    ids = [str(item) for item in change_ids if str(item).strip()]
    unique = list(dict.fromkeys(ids))
    if unchanged or (not unique and docs_only):
        return {
            "classification": "non_breaking",
            "reason": "unchanged_or_documentation_only",
            "policy_version": POLICY_VERSION,
            "unknown": False,
        }
    if not unique and not docs_only:
        return {
            "classification": "unknown",
            "reason": "no_change_identifiers_and_structure_not_established",
            "policy_version": POLICY_VERSION,
            "unknown": True,
        }
    breaking = [item for item in unique if item in _BREAKING_IDS]
    unknown = [item for item in unique if item not in _BREAKING_IDS and item not in _NON_BREAKING_IDS]
    if breaking:
        return {
            "classification": "breaking",
            "reason": "consumer_incompatible_change_identifiers",
            "breaking_ids": breaking,
            "policy_version": POLICY_VERSION,
            "unknown": False,
        }
    if unknown:
        return {
            "classification": "unknown",
            "reason": "unmapped_change_identifiers",
            "unmapped_ids": unknown,
            "policy_version": POLICY_VERSION,
            "unknown": True,
        }
    return {
        "classification": "non_breaking",
        "reason": "additive_or_documentation_change_identifiers",
        "policy_version": POLICY_VERSION,
        "unknown": False,
    }


def classify_engine_findings(
    findings: Iterable[dict[str, Any]],
    *,
    docs_only: bool = False,
    unchanged: bool = False,
) -> dict[str, Any]:
    """Classify oasdiff findings using identifiers rather than severity.

    Args:
        findings (Iterable[dict[str, Any]]): Engine findings with ``id`` and optional
            ``level``.
        docs_only (bool): Documentation-only structural result.
        unchanged (bool): Unchanged structural result.

    Returns:
        dict[str, Any]: Evaluation classification plus recorded severities.
    """
    rows = list(findings)
    classified = classify_change_ids(
        (str(item.get("id") or "") for item in rows),
        docs_only=docs_only,
        unchanged=unchanged,
    )
    classified["engine_severities"] = [item.get("level") for item in rows]
    classified["raw_detection_count"] = len(rows)
    classified["note"] = "Engine severity is provenance only and does not decide compatibility."
    return classified
