"""Map oasdiff change ids to the closed ChangeCategory enum.

Unmapped ids become ``unknown``. That does not by itself force evidence
``non_breaking``. Mapping uses real v1.44.0 changelog ids; invented ids
are not listed. A wrong label is not used as a fallback.
"""

from __future__ import annotations

import re

from domain.contract_change.models import ChangeCategory

_EXACT: dict[str, ChangeCategory] = {
    "api-path-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-path-removed-with-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-path-removed-before-sunset": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-without-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-with-deprecation": ChangeCategory.ENDPOINT_REMOVED,
    "api-removed-before-sunset": ChangeCategory.ENDPOINT_REMOVED,
    "endpoint-added": ChangeCategory.ENDPOINT_ADDED,
    "api-schema-removed": ChangeCategory.OTHER,
}

_FIELD_ADDED = re.compile(
    r"(?:^new-(?:optional|required)-request-property(?:-with-default)?$|"
    r"(?:request|response)-(?:optional-|required-|required-write-only-|"
    r"optional-write-only-)?property-added$)"
)
_FIELD_REMOVED = re.compile(
    r"(?:request-property-removed(?:-before-sunset|-with-deprecation)?|"
    r"response-(?:optional-|required-|required-write-only-|"
    r"optional-write-only-)?property-removed(?:-before-sunset|-with-deprecation)?)$"
)


def change_category(change_id: str) -> ChangeCategory:
    """Return the category for *change_id*, or ``unknown`` when unmapped."""
    exact = _EXACT.get(change_id)
    if exact is not None:
        return exact
    if "security" in change_id:
        return ChangeCategory.AUTH_SECURITY
    if change_id.startswith(("endpoint-", "api-path-", "api-removed")):
        if "added" in change_id:
            return ChangeCategory.ENDPOINT_ADDED
        if "removed" in change_id:
            return ChangeCategory.ENDPOINT_REMOVED
        return ChangeCategory.ENDPOINT_MODIFIED
    if change_id.startswith(
        (
            "api-deprecated",
            "api-invalid-stability",
            "api-stability",
            "api-sunset",
            "api-operation-id",
            "sunset-",
        )
    ):
        return ChangeCategory.ENDPOINT_MODIFIED
    if "request-header" in change_id or change_id == "new-required-request-header-property":
        return ChangeCategory.PARAMETER_VALIDATION
    if "status" in change_id and change_id.startswith("response-"):
        return ChangeCategory.HTTP_STATUS
    if "parameter" in change_id or change_id.startswith(
        ("new-optional-request", "new-required-request", "new-request-path")
    ):
        if "property" in change_id and "parameter" not in change_id:
            pass
        else:
            return ChangeCategory.PARAMETER_VALIDATION
    if "became-required" in change_id or "became-optional" in change_id:
        return ChangeCategory.REQUIRED_OPTIONAL
    if _FIELD_ADDED.search(change_id):
        return ChangeCategory.FIELD_ADDED
    if _FIELD_REMOVED.search(change_id):
        return ChangeCategory.FIELD_REMOVED
    if (
        "type-changed" in change_id
        or "type-generalized" in change_id
        or "type-compatible" in change_id
        or "list-of-types" in change_id
        or change_id.endswith("-format-changed")
        or "-format-" in change_id
    ):
        return ChangeCategory.TYPE_FORMAT
    if change_id.startswith(("request-body-", "request-property-", "request-read-only-", "request-required-property-", "request-optional-property-", "request-write-only-")):
        return ChangeCategory.REQUEST_SCHEMA
    if change_id.startswith(
        (
            "response-body-",
            "response-property-",
            "response-header-",
            "response-media",
            "response-mediatype",
            "response-optional-",
            "response-required-",
            "response-write-only-",
            "optional-response-header",
            "required-response-header",
        )
    ):
        return ChangeCategory.RESPONSE_SCHEMA
    if change_id.startswith(("api-version", "api-tag", "webhook-")):
        return ChangeCategory.OTHER
    return ChangeCategory.UNKNOWN
