"""Native mapper and client_supplied parse for create metadata (#648)."""

from __future__ import annotations

import json

import pytest

from application.work_items.create_metadata import (
    map_native_create_metadata,
    parse_client_supplied_create_metadata,
)
from application.work_items.create_models import MAX_CLIENT_METADATA_BYTES
from application.work_items.errors import (
    ClientMetadataRejectedError,
    TemporarilyUnavailableError,
)
from application.work_items.models import (
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    ProjectConfiguration,
    ProviderOption,
    Section,
)


def _option(key: str, kind: str = "work_item_type") -> ProviderOption:
    return ProviderOption(provider_key=key, display_name=key, kind=kind)


def _project(
    *,
    project: str = "ENG",
    types: Section[ProviderOption] | None = None,
) -> ProjectConfiguration:
    return ProjectConfiguration(
        project=project,
        work_item_types=types if types is not None else Section.of((_option("10001"),)),
        components=Section.of((_option("1", "component"),)),
        link_types=Section.of((_option("relates", "link"),)),
    )


def _create(
    *,
    project: str = "ENG",
    type_key: str = "10001",
    fields: Section[ConfigurationField] | None = None,
    users: Section[AssignableUser] | None = None,
) -> CreateConfiguration:
    return CreateConfiguration(
        project=project,
        work_item_type=_option(type_key),
        fields=fields
        if fields is not None
        else Section.of(
            (
                ConfigurationField(
                    provider_key="summary",
                    display_name="Summary",
                    kind="text",
                    required=True,
                    allowed_values_mode="none",
                    provider_metadata={"allowed_values_truncated": True},
                ),
            )
        ),
        assignable_users=users
        if users is not None
        else Section.of(
            (AssignableUser(provider_key="u1", display_name="Ada"),),
            truncated=True,
        ),
    )


def _client_skeleton(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "schema_version": 1,
        "provider_kind": "jira",
        "project": "ENG",
        "work_item_type": "10001",
        "work_item_types": [{"provider_key": "10001", "display_name": "Bug"}],
        "fields": [
            {
                "provider_key": "summary",
                "display_name": "Summary",
                "kind": "text",
                "required": True,
                "has_default": False,
                "allowed_values_mode": "none",
                "allowed_values_truncated": False,
                "custom": False,
            }
        ],
        "assignable_users": [],
        "components": [],
        "link_types": [],
    }
    base.update(overrides)
    return base


def test_map_native_lifts_truncation_and_forces_provenance() -> None:
    meta = map_native_create_metadata("jira", _project(), _create())
    assert meta.provenance == "native_discovery"
    assert meta.schema_version is None
    assert meta.provider_kind == "jira"
    assert meta.project == "ENG"
    assert meta.work_item_type == "10001"
    assert meta.fields.items[0].allowed_values_truncated is True
    assert meta.assignable_users.truncated is True
    assert meta.components.supported is True
    assert meta.link_types.items[0].provider_key == "relates"


def test_map_native_marks_assignee_field() -> None:
    create = _create(
        fields=Section.of(
            (
                ConfigurationField(
                    provider_key="summary",
                    display_name="Summary",
                    kind="text",
                    required=True,
                    allowed_values_mode="none",
                ),
                ConfigurationField(
                    provider_key="System.AssignedTo",
                    display_name="Assigned To",
                    kind="user",
                    allowed_values_mode="none",
                    provider_metadata={"is_assignee": True},
                ),
                ConfigurationField(
                    provider_key="assignee",
                    display_name="Assignee key without marker",
                    kind="user",
                    allowed_values_mode="none",
                ),
                ConfigurationField(
                    provider_key="reporter",
                    display_name="Reporter",
                    kind="user",
                    allowed_values_mode="none",
                ),
            )
        )
    )
    meta = map_native_create_metadata("jira", _project(), create)
    by_key = {field.provider_key: field for field in meta.fields.items}
    assert by_key["System.AssignedTo"].is_assignee is True
    assert by_key["assignee"].is_assignee is False
    assert by_key["reporter"].is_assignee is False


def test_map_native_project_mismatch_raises() -> None:
    with pytest.raises(TemporarilyUnavailableError):
        map_native_create_metadata("jira", _project(project="ENG"), _create(project="OPS"))


def test_map_native_missing_type_in_supported_section_raises() -> None:
    with pytest.raises(TemporarilyUnavailableError):
        map_native_create_metadata(
            "jira",
            _project(types=Section.of((_option("10001"),))),
            _create(type_key="10099"),
        )


def test_parse_client_supplied_happy_path() -> None:
    meta = parse_client_supplied_create_metadata(json.dumps(_client_skeleton()))
    assert meta.provenance == "client_supplied"
    assert meta.schema_version == 1
    assert meta.work_item_type == "10001"
    assert meta.fields.items[0].provider_key == "summary"


def test_parse_rejects_over_byte_cap_without_echoing_input() -> None:
    raw = "x" * (MAX_CLIENT_METADATA_BYTES + 1)
    with pytest.raises(ClientMetadataRejectedError) as caught:
        parse_client_supplied_create_metadata(raw)
    assert raw[:32] not in str(caught.value)
    assert str(caught.value) == ClientMetadataRejectedError.message


def test_parse_accepts_at_byte_cap_and_rejects_limit_plus_one() -> None:
    skeleton = {
        "schema_version": 1,
        "provider_kind": "jira",
        "project": "ENG",
        "work_item_type": "1",
        "work_item_types": [],
        "fields": [
            {
                "provider_key": "summary",
                "display_name": "Summary",
                "kind": "text",
                "required": False,
                "has_default": False,
                "allowed_values_mode": "none",
                "allowed_values_truncated": False,
                "custom": False,
                "provider_metadata": {},
            }
        ],
        "assignable_users": [],
        "components": [],
        "link_types": [],
    }
    # Fill provider_metadata with bounded note keys until raw length hits the cap.
    notes: dict[str, str] = {}
    at_limit = ""
    for i in range(400):
        notes[f"n{i:03d}"] = "x" * 200
        skeleton["fields"][0]["provider_metadata"] = notes  # type: ignore[index]
        candidate = json.dumps(skeleton, separators=(",", ":"))
        if len(candidate.encode("utf-8")) > MAX_CLIENT_METADATA_BYTES:
            notes.popitem()
            skeleton["fields"][0]["provider_metadata"] = notes  # type: ignore[index]
            break
        at_limit = candidate
    # Stretch last value to land exactly on the cap when possible.
    if notes:
        key = next(reversed(notes))
        budget = MAX_CLIENT_METADATA_BYTES - len(at_limit.encode("utf-8"))
        if budget > 0:
            notes[key] = notes[key] + ("y" * min(budget, MAX_CLIENT_METADATA_BYTES))
            # shrink until at or under cap
            while True:
                at_limit = json.dumps(skeleton, separators=(",", ":"))
                size = len(at_limit.encode("utf-8"))
                if size <= MAX_CLIENT_METADATA_BYTES:
                    # grow by 1 toward exact when under
                    if size < MAX_CLIENT_METADATA_BYTES and len(notes[key]) < 256:
                        notes[key] = notes[key] + "z"
                        continue
                    break
                notes[key] = notes[key][:-1]
    assert at_limit
    assert len(at_limit.encode("utf-8")) <= MAX_CLIENT_METADATA_BYTES
    parse_client_supplied_create_metadata(at_limit)

    over = at_limit + " "
    if len(over.encode("utf-8")) <= MAX_CLIENT_METADATA_BYTES:
        over = at_limit + (" " * (MAX_CLIENT_METADATA_BYTES + 1 - len(at_limit.encode("utf-8"))))
    assert len(over.encode("utf-8")) > MAX_CLIENT_METADATA_BYTES
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(over)


def test_parse_rejects_collection_cap() -> None:
    types = [{"provider_key": f"t{i}", "display_name": "T"} for i in range(501)]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(work_item_types=types), separators=(",", ":"))
        )


def test_parse_rejects_unknown_and_forbidden_keys() -> None:
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(provenance="native_discovery"))
        )
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(json.dumps(_client_skeleton(workspace_id="ws")))
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(json.dumps(_client_skeleton(api_token="x")))
    fields = [
        {
            "provider_key": "summary",
            "display_name": "Summary",
            "kind": "text",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "none",
            "allowed_values_truncated": False,
            "custom": False,
            "provider_metadata": {"accessToken": "secret"},
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(json.dumps(_client_skeleton(fields=fields)))


def test_parse_rejects_bearer_values_and_depth() -> None:
    fields = [
        {
            "provider_key": "summary",
            "display_name": "Bearer abc",
            "kind": "text",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "none",
            "allowed_values_truncated": False,
            "custom": False,
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(json.dumps(_client_skeleton(fields=fields)))

    bag: dict[str, object] = {}
    node: dict[str, object] = bag
    for _ in range(10):
        child: dict[str, object] = {}
        node["child"] = child
        node = child
    deep_fields = [
        {
            "provider_key": "summary",
            "display_name": "Summary",
            "kind": "text",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "none",
            "allowed_values_truncated": False,
            "custom": False,
            "provider_metadata": bag,
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(fields=deep_fields))
        )


def test_parse_rejects_json_recursion_error_as_client_metadata_rejected() -> None:
    nested = '{"fields":' + ("[" * 10_000) + ("]" * 10_000) + "}"
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(nested)


def test_parse_rejects_coerced_bool_and_schema_version_true() -> None:
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(schema_version=True))
        )
    bad_required = [
        {
            "provider_key": "summary",
            "display_name": "Summary",
            "kind": "text",
            "required": "false",
            "has_default": False,
            "allowed_values_mode": "none",
            "allowed_values_truncated": False,
            "custom": False,
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(fields=bad_required))
        )
    bad_truncated = [
        {
            "provider_key": "priority",
            "display_name": "Priority",
            "kind": "choice",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "inline",
            "allowed_values": [{"provider_key": "1", "display_name": "One"}],
            "allowed_values_truncated": "false",
            "custom": False,
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(fields=bad_truncated))
        )


def test_parse_allows_basic_support_labels_rejects_basic_auth() -> None:
    fields = [
        {
            "provider_key": "tier",
            "display_name": "Tier",
            "kind": "choice",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "inline",
            "allowed_values": [
                {"provider_key": "basic", "display_name": "Basic support"},
                {"provider_key": "premium", "display_name": "Premium support"},
            ],
            "allowed_values_truncated": False,
            "custom": False,
        }
    ]
    meta = parse_client_supplied_create_metadata(json.dumps(_client_skeleton(fields=fields)))
    assert meta.fields.items[0].allowed_values is not None
    assert meta.fields.items[0].allowed_values[0].display_name == "Basic support"

    secret_fields = [
        {
            "provider_key": "summary",
            "display_name": "Summary",
            "kind": "text",
            "required": False,
            "has_default": False,
            "allowed_values_mode": "none",
            "allowed_values_truncated": False,
            "custom": False,
            "provider_metadata": {"note": "Basic dXNlcjpwYXNzd29yZA=="},
        }
    ]
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata(
            json.dumps(_client_skeleton(fields=secret_fields))
        )


def test_parse_rejects_malformed_json() -> None:
    with pytest.raises(ClientMetadataRejectedError):
        parse_client_supplied_create_metadata("{not-json")
