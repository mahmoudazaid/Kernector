"""Pure create payload validation against CreateMetadata (#648)."""

from __future__ import annotations

from application.work_items.create_models import (
    CreateFieldSpec,
    CreateMetadata,
    CreateValidationIssue,
    CreateValidationReport,
    CreateWorkItemPayload,
    FieldValue,
    MultiOptionValue,
    OptionValue,
    UserValue,
    field_value_compatible,
    mapped_field_kind,
)


def validate_create_payload(
    payload: CreateWorkItemPayload,
    metadata: CreateMetadata,
) -> CreateValidationReport:
    """Collect every validation issue; never raise on the first failure."""
    issues: list[CreateValidationIssue] = []

    if (
        payload.provider_kind != metadata.provider_kind
        or payload.project != metadata.project
        or payload.work_item_type != metadata.work_item_type
    ):
        issues.append(CreateValidationIssue(None, "metadata_mismatch"))

    if (
        payload.execution_mode == "kernector_managed"
        and metadata.provenance == "client_supplied"
    ):
        issues.append(CreateValidationIssue(None, "untrusted_metadata_for_managed_write"))

    _validate_work_item_type(payload, metadata, issues)
    if not metadata.fields.supported:
        issues.append(CreateValidationIssue(None, "metadata_insufficient"))
        return _report(issues)

    if metadata.fields.truncated:
        # Cap may hide required fields or accept keys that belong beyond the list.
        issues.append(CreateValidationIssue(None, "metadata_insufficient"))

    by_key = {field.provider_key: field for field in metadata.fields.items}
    for key in payload.fields:
        if key not in by_key:
            code = "unverified_value" if metadata.fields.truncated else "unknown_field"
            issues.append(CreateValidationIssue(key, code))

    for field in metadata.fields.items:
        if field.required and not field.has_default and field.provider_key not in payload.fields:
            issues.append(CreateValidationIssue(field.provider_key, "missing_required"))

    for key, value in payload.fields.items():
        field = by_key.get(key)
        if field is None:
            continue
        _validate_field_value(field, value, metadata, issues)

    _validate_relationships(payload, metadata, issues)
    return _report(issues)


def _validate_work_item_type(
    payload: CreateWorkItemPayload,
    metadata: CreateMetadata,
    issues: list[CreateValidationIssue],
) -> None:
    types = metadata.work_item_types
    if not types.supported:
        issues.append(CreateValidationIssue(None, "metadata_insufficient"))
        return
    keys = {item.provider_key for item in types.items}
    if payload.work_item_type in keys:
        return
    if types.truncated:
        issues.append(CreateValidationIssue(None, "metadata_insufficient"))
    else:
        issues.append(CreateValidationIssue(None, "unsupported_work_item_type"))


def _validate_field_value(
    field: CreateFieldSpec,
    value: FieldValue,
    metadata: CreateMetadata,
    issues: list[CreateValidationIssue],
) -> None:
    key = field.provider_key
    if not mapped_field_kind(field.kind):
        issues.append(CreateValidationIssue(key, "unsupported_field_kind"))
        return
    if not field_value_compatible(value, field.kind):
        issues.append(CreateValidationIssue(key, "kind_mismatch"))
        return

    if isinstance(value, UserValue):
        if field.is_assignee:
            _validate_assignee(key, value, metadata, issues)
        else:
            # Assignable listing is project-assignee scoped; other user fields
            # are shape-checked only.
            issues.append(CreateValidationIssue(key, "unverified_value"))
        return

    if field.allowed_values_mode == "none":
        return

    if field.allowed_values_mode == "search_required":
        issues.append(CreateValidationIssue(key, "unverified_value"))
        return

    # inline
    allowed_keys = {
        option.provider_key for option in (field.allowed_values or ())
    }
    candidate_keys = _option_keys(value)
    missing = [k for k in candidate_keys if k not in allowed_keys]
    if not missing:
        return
    if field.allowed_values_truncated:
        issues.append(CreateValidationIssue(key, "unverified_value"))
    else:
        issues.append(CreateValidationIssue(key, "out_of_range"))


def _validate_assignee(
    key: str,
    value: UserValue,
    metadata: CreateMetadata,
    issues: list[CreateValidationIssue],
) -> None:
    users = metadata.assignable_users
    if not users.supported:
        issues.append(CreateValidationIssue(key, "unsupported_capability"))
        return
    known = {user.provider_key for user in users.items}
    if value.provider_key in known:
        return
    if users.truncated:
        issues.append(CreateValidationIssue(key, "unverified_value"))
    else:
        issues.append(CreateValidationIssue(key, "not_assignable"))


def _validate_relationships(
    payload: CreateWorkItemPayload,
    metadata: CreateMetadata,
    issues: list[CreateValidationIssue],
) -> None:
    if not payload.relationships:
        return
    if not metadata.relationships_supported or not metadata.link_types.supported:
        issues.append(CreateValidationIssue(None, "unsupported_capability"))
        return
    known = {item.provider_key for item in metadata.link_types.items}
    for rel in payload.relationships:
        if rel.link_type in known:
            continue
        if metadata.link_types.truncated:
            issues.append(CreateValidationIssue(None, "unverified_value"))
        else:
            issues.append(CreateValidationIssue(None, "unknown_link_type"))


def _option_keys(value: FieldValue) -> tuple[str, ...]:
    if isinstance(value, OptionValue):
        return (value.provider_key,)
    if isinstance(value, MultiOptionValue):
        return value.provider_keys
    return ()


def _report(issues: list[CreateValidationIssue]) -> CreateValidationReport:
    ordered = tuple(
        sorted(issues, key=lambda issue: (issue.field_key or "", issue.code))
    )
    return CreateValidationReport(issues=ordered)
