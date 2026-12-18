"""Map oasdiff change ids to the closed ChangeCategory enum.

Unmapped ids become ``unknown``. That does not by itself force evidence
``non_breaking``.
"""

from __future__ import annotations

from domain.contract_change.models import ChangeCategory

_EXACT: dict[str, ChangeCategory] = {
    "api-path-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-path-added": ChangeCategory.ENDPOINT_ADDED,
    "api-path-operations-changed": ChangeCategory.ENDPOINT_MODIFIED,
    "request-body-added-required": ChangeCategory.REQUEST_SCHEMA,
    "request-body-became-required": ChangeCategory.REQUEST_SCHEMA,
    "request-body-removed": ChangeCategory.REQUEST_SCHEMA,
    "response-property-type-changed": ChangeCategory.TYPE_FORMAT,
    "response-property-format-changed": ChangeCategory.TYPE_FORMAT,
    "response-required-property-removed": ChangeCategory.FIELD_REMOVED,
    "response-property-removed": ChangeCategory.FIELD_REMOVED,
    "response-property-added": ChangeCategory.FIELD_ADDED,
    "response-required-property-added": ChangeCategory.REQUIRED_OPTIONAL,
    "response-property-became-optional": ChangeCategory.REQUIRED_OPTIONAL,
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
    return _EXACT.get(change_id, ChangeCategory.UNKNOWN)
