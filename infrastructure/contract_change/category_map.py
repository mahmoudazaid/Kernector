"""Map oasdiff change ids to the closed ChangeCategory enum.

Unmapped ids become ``unknown``. That does not by itself force evidence
``non_breaking``. Mapping uses real v1.44.0 changelog ids; invented ids
are not listed.
"""

from __future__ import annotations

from domain.contract_change.models import ChangeCategory

_EXACT: dict[str, ChangeCategory] = {
    "api-path-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-path-removed-with-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-path-removed-before-sunset": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-with-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-before-sunset": ChangeCategory.ENDPOINT_REMOVED,
    "endpoint-added": ChangeCategory.ENDPOINT_ADDED,
    "request-body-added-required": ChangeCategory.REQUEST_SCHEMA,
    "request-body-became-required": ChangeCategory.REQUEST_SCHEMA,
    "request-body-removed": ChangeCategory.REQUEST_SCHEMA,
    "response-success-status-removed": ChangeCategory.HTTP_STATUS,
    "response-success-status-added": ChangeCategory.HTTP_STATUS,
    "api-security-removed": ChangeCategory.AUTH_SECURITY,
    "api-security-added": ChangeCategory.AUTH_SECURITY,
    "request-parameter-removed": ChangeCategory.PARAMETER_VALIDATION,
    "request-parameter-became-required": ChangeCategory.PARAMETER_VALIDATION,
    "new-required-request-parameter": ChangeCategory.PARAMETER_VALIDATION,
}


def change_category(change_id: str) -> ChangeCategory:
    """Return the category for *change_id*, or ``unknown`` when unmapped."""
    exact = _EXACT.get(change_id)
    if exact is not None:
        return exact
    lowered = change_id.lower()
    if "security" in lowered:
        return ChangeCategory.AUTH_SECURITY
    if lowered.startswith("endpoint-") or lowered.startswith("api-path-") or lowered.startswith(
        "api-removed"
    ):
        if "added" in lowered:
            return ChangeCategory.ENDPOINT_ADDED
        if "removed" in lowered:
            return ChangeCategory.ENDPOINT_REMOVED
        return ChangeCategory.ENDPOINT_MODIFIED
    if "request-body" in lowered or lowered.startswith("request-body"):
        return ChangeCategory.REQUEST_SCHEMA
    if "parameter" in lowered:
        return ChangeCategory.PARAMETER_VALIDATION
    if "status" in lowered:
        return ChangeCategory.HTTP_STATUS
    if "format" in lowered or "type-changed" in lowered or lowered.endswith("-type-changed"):
        return ChangeCategory.TYPE_FORMAT
    if "became-required" in lowered or "became-optional" in lowered or "required" in lowered:
        return ChangeCategory.REQUIRED_OPTIONAL
    if "property-removed" in lowered or lowered.endswith("-removed"):
        if "property" in lowered or "schema" in lowered:
            return ChangeCategory.FIELD_REMOVED
    if "property-added" in lowered or (
        lowered.endswith("-added") and "property" in lowered
    ):
        return ChangeCategory.FIELD_ADDED
    if "property" in lowered and ("type" in lowered or "format" in lowered):
        return ChangeCategory.TYPE_FORMAT
    if "property" in lowered:
        return ChangeCategory.ENDPOINT_MODIFIED
    return ChangeCategory.UNKNOWN
