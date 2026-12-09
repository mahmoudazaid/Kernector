"""Pure create payload validator (#648)."""

from __future__ import annotations

import pytest

from application.work_items.create_models import (
    CreateFieldSpec,
    CreateMetadata,
    CreateWorkItemPayload,
    LabelsValue,
    MultiOptionValue,
    NumberValue,
    OptionValue,
    RelationshipRequest,
    TextValue,
    UserValue,
)
from application.work_items.create_validator import validate_create_payload
from application.work_items.errors import (
    CreateValidationFailedError,
    MetadataInsufficientError,
    UnsupportedWorkItemTypeError,
)
from application.work_items.models import AssignableUser, ProviderOption, Section


def _type(key: str, name: str | None = None) -> ProviderOption:
    return ProviderOption(provider_key=key, display_name=name or key, kind="work_item_type")


def _field(
    key: str,
    *,
    kind: str = "text",
    required: bool = False,
    has_default: bool = False,
    mode: str = "none",
    allowed: tuple[ProviderOption, ...] | None = None,
    truncated: bool = False,
    is_assignee: bool | None = None,
) -> CreateFieldSpec:
    return CreateFieldSpec(
        provider_key=key,
        display_name=key,
        kind=kind,
        required=required,
        has_default=has_default,
        allowed_values=allowed,
        allowed_values_mode=mode,  # type: ignore[arg-type]
        allowed_values_truncated=truncated,
        is_assignee=key == "assignee" if is_assignee is None else is_assignee,
    )


def _meta(
    *,
    provenance: str = "native_discovery",
    provider_kind: str = "jira",
    project: str = "ENG",
    work_item_type: str = "10001",
    types: Section[ProviderOption] | None = None,
    fields: Section[CreateFieldSpec] | None = None,
    users: Section[AssignableUser] | None = None,
    link_types: Section[ProviderOption] | None = None,
    relationships_supported: bool = True,
) -> CreateMetadata:
    return CreateMetadata(
        provenance=provenance,  # type: ignore[arg-type]
        provider_kind=provider_kind,
        project=project,
        work_item_type=work_item_type,
        work_item_types=types
        if types is not None
        else Section.of((_type("10001", "Bug"),)),
        fields=fields
        if fields is not None
        else Section.of((_field("summary", required=True),)),
        assignable_users=users if users is not None else Section.of(()),
        components=Section.of(()),
        link_types=link_types if link_types is not None else Section.of(()),
        relationships_supported=relationships_supported,
        schema_version=1 if provenance == "client_supplied" else None,
    )


def _payload(
    *,
    provider_kind: str = "jira",
    project: str = "ENG",
    work_item_type: str = "10001",
    fields: dict | None = None,
    mode: str = "kernector_managed",
    relationships: tuple[RelationshipRequest, ...] = (),
) -> CreateWorkItemPayload:
    return CreateWorkItemPayload(
        provider_kind=provider_kind,
        project=project,
        work_item_type=work_item_type,
        fields={"summary": TextValue("title")} if fields is None else fields,
        execution_mode=mode,  # type: ignore[arg-type]
        relationships=relationships,
    )


def test_binding_mismatch() -> None:
    report = validate_create_payload(
        _payload(project="OPS"),
        _meta(project="ENG"),
    )
    assert any(i.code == "metadata_mismatch" for i in report.issues)


def test_untrusted_metadata_for_managed_write() -> None:
    report = validate_create_payload(
        _payload(mode="kernector_managed"),
        _meta(provenance="client_supplied"),
    )
    assert any(i.code == "untrusted_metadata_for_managed_write" for i in report.issues)


@pytest.mark.parametrize(
    "type_key",
    ["Bug", "Task", "Story", "Epic", "Test", "Test Plan", "Test Set", "CustomThing"],
)
def test_representable_types_when_reported(type_key: str) -> None:
    key = type_key.replace(" ", "_")
    meta = _meta(
        work_item_type=key,
        types=Section.of((_type(key, type_key),)),
        fields=Section.of((_field("summary", required=True),)),
    )
    report = validate_create_payload(
        _payload(work_item_type=key),
        meta,
    )
    assert report.is_valid


def test_unsupported_work_item_type() -> None:
    report = validate_create_payload(
        _payload(work_item_type="99999"),
        _meta(work_item_type="99999", types=Section.of((_type("10001"),))),
    )
    assert any(i.code == "unsupported_work_item_type" for i in report.issues)
    with pytest.raises(UnsupportedWorkItemTypeError) as caught:
        report.raise_if_invalid()
    assert "99999" not in str(caught.value)


def test_types_truncated_without_key_is_metadata_insufficient() -> None:
    report = validate_create_payload(
        _payload(work_item_type="10099"),
        _meta(types=Section.of((_type("10001"),), truncated=True)),
    )
    assert any(i.code == "metadata_insufficient" for i in report.issues)


def test_fields_unsupported_is_metadata_insufficient() -> None:
    report = validate_create_payload(
        _payload(),
        _meta(fields=Section.unsupported()),
    )
    assert any(i.code == "metadata_insufficient" for i in report.issues)
    with pytest.raises(MetadataInsufficientError):
        report.raise_if_invalid()


def test_unknown_field() -> None:
    report = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "bogus": TextValue("x")}),
        _meta(),
    )
    assert any(i.code == "unknown_field" and i.field_key == "bogus" for i in report.issues)


def test_missing_required() -> None:
    report = validate_create_payload(
        _payload(fields={}),
        _meta(fields=Section.of((_field("summary", required=True),))),
    )
    assert any(i.code == "missing_required" and i.field_key == "summary" for i in report.issues)


def test_required_with_default_ok() -> None:
    report = validate_create_payload(
        _payload(fields={}),
        _meta(fields=Section.of((_field("priority", required=True, has_default=True),))),
    )
    assert report.is_valid


def test_kind_mismatch_and_unsupported_field_kind() -> None:
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", kind="text", required=True),
                _field("watchers", kind="group"),
            )
        )
    )
    report = validate_create_payload(
        _payload(
            fields={
                "summary": NumberValue(1),
                "watchers": TextValue("g"),
            }
        ),
        meta,
    )
    assert any(i.code == "kind_mismatch" and i.field_key == "summary" for i in report.issues)
    assert any(
        i.code == "unsupported_field_kind" and i.field_key == "watchers" for i in report.issues
    )


def test_inline_out_of_range() -> None:
    allowed = (ProviderOption(provider_key="2", display_name="High", kind="choice"),)
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("priority", kind="choice", mode="inline", allowed=allowed),
            )
        )
    )
    report = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "priority": OptionValue("9")}),
        meta,
    )
    assert any(i.code == "out_of_range" for i in report.issues)


def test_inline_truncated_unverified() -> None:
    allowed = (ProviderOption(provider_key="2", display_name="High", kind="choice"),)
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field(
                    "priority",
                    kind="choice",
                    mode="inline",
                    allowed=allowed,
                    truncated=True,
                ),
            )
        )
    )
    report = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "priority": OptionValue("9")}),
        meta,
    )
    assert report.is_valid
    assert any(i.code == "unverified_value" for i in report.issues)


def test_search_required_unverified() -> None:
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("component", kind="component", mode="search_required"),
            )
        )
    )
    report = validate_create_payload(
        _payload(
            fields={"summary": TextValue("t"), "component": OptionValue("c1")}
        ),
        meta,
    )
    assert report.is_valid
    assert any(i.code == "unverified_value" for i in report.issues)


def test_assignee_not_assignable_and_truncated() -> None:
    users = Section.of(
        (AssignableUser(provider_key="u1", display_name="Ada"),),
    )
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("assignee", kind="user"),
            )
        ),
        users=users,
    )
    report = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "assignee": UserValue("u9")}),
        meta,
    )
    assert any(i.code == "not_assignable" for i in report.issues)

    truncated = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("assignee", kind="user"),
            )
        ),
        users=Section.of(
            (AssignableUser(provider_key="u1", display_name="Ada"),),
            truncated=True,
        ),
    )
    report2 = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "assignee": UserValue("u9")}),
        truncated,
    )
    assert report2.is_valid
    assert any(i.code == "unverified_value" for i in report2.issues)


def test_assignee_unsupported_capability() -> None:
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("assignee", kind="user"),
            )
        ),
        users=Section.unsupported(),
    )
    report = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "assignee": UserValue("u1")}),
        meta,
    )
    assert any(i.code == "unsupported_capability" for i in report.issues)


def test_non_assignee_user_fields_are_unverified_not_assignable() -> None:
    users = Section.of((AssignableUser(provider_key="acc-dev", display_name="Dev"),))
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("assignee", kind="user"),
                _field("reporter", kind="user"),
                _field("customfield_10100", kind="user"),
            )
        ),
        users=users,
    )
    report = validate_create_payload(
        _payload(
            fields={
                "summary": TextValue("t"),
                "assignee": UserValue("acc-dev"),
                "reporter": UserValue("acc-stakeholder"),
                "customfield_10100": UserValue("acc-qa"),
            }
        ),
        meta,
    )
    assert report.is_valid
    assert {i.field_key for i in report.issues if i.code == "unverified_value"} == {
        "reporter",
        "customfield_10100",
    }
    assert not any(i.code == "not_assignable" for i in report.issues)

    unsupported_users = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("reporter", kind="user"),
            )
        ),
        users=Section.unsupported(),
    )
    report2 = validate_create_payload(
        _payload(
            fields={
                "summary": TextValue("t"),
                "reporter": UserValue("acc-stakeholder"),
            }
        ),
        unsupported_users,
    )
    assert report2.is_valid
    assert any(
        i.code == "unverified_value" and i.field_key == "reporter" for i in report2.issues
    )
    assert not any(i.code == "unsupported_capability" for i in report2.issues)


def test_truncated_fields_section_is_metadata_insufficient() -> None:
    meta = _meta(
        fields=Section.of((_field("summary", required=True),), truncated=True),
    )
    report = validate_create_payload(_payload(), meta)
    assert any(i.code == "metadata_insufficient" for i in report.issues)
    assert not report.is_valid

    unknown_beyond_cap = validate_create_payload(
        _payload(fields={"summary": TextValue("t"), "hidden_required": TextValue("x")}),
        meta,
    )
    assert any(i.code == "metadata_insufficient" for i in unknown_beyond_cap.issues)
    assert any(
        i.code == "unverified_value" and i.field_key == "hidden_required"
        for i in unknown_beyond_cap.issues
    )
    assert not any(i.code == "unknown_field" for i in unknown_beyond_cap.issues)


def test_relationships_rules() -> None:
    unsupported = validate_create_payload(
        _payload(relationships=(RelationshipRequest(link_type="blocks", target="ENG-2"),)),
        _meta(link_types=Section.unsupported()),
    )
    assert any(i.code == "unsupported_capability" for i in unsupported.issues)

    unknown = validate_create_payload(
        _payload(relationships=(RelationshipRequest(link_type="blocks", target="ENG-2"),)),
        _meta(
            link_types=Section.of(
                (ProviderOption(provider_key="relates", display_name="Relates", kind="link"),)
            )
        ),
    )
    assert any(i.code == "unknown_link_type" for i in unknown.issues)


def test_multi_issue_stable_order_and_fixed_error_str() -> None:
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", kind="text", required=True),
                _field("priority", kind="choice", mode="inline", allowed=()),
            )
        )
    )
    report = validate_create_payload(
        _payload(
            fields={
                "priority": OptionValue("x"),
                "zz": TextValue("nope"),
                "summary": NumberValue(3),
            }
        ),
        meta,
    )
    keys = [(i.field_key or "", i.code) for i in report.issues]
    assert keys == sorted(keys)
    with pytest.raises(CreateValidationFailedError) as caught:
        report.raise_if_invalid()
    message = str(caught.value)
    assert "summary" not in message
    assert "priority" not in message
    assert "zz" not in message


def test_labels_and_multi_option_ok() -> None:
    meta = _meta(
        fields=Section.of(
            (
                _field("summary", required=True),
                _field("labels", kind="multi_text"),
                _field(
                    "components",
                    kind="multi_component",
                    mode="inline",
                    allowed=(
                        ProviderOption(provider_key="1", display_name="API", kind="component"),
                    ),
                ),
            )
        )
    )
    report = validate_create_payload(
        _payload(
            fields={
                "summary": TextValue("t"),
                "labels": LabelsValue(("a", "b")),
                "components": MultiOptionValue(("1",)),
            }
        ),
        meta,
    )
    assert report.is_valid
