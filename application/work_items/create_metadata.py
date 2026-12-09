"""Build CreateMetadata from native #410 configs or client_supplied v1 (#648)."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Mapping, Sequence
from typing import Any

from application.work_items.create_models import (
    CLIENT_SUPPLIED_SCHEMA_VERSION,
    MAX_ALLOWED_VALUES,
    MAX_ASSIGNABLE_USERS,
    MAX_CLIENT_DEPTH,
    MAX_CLIENT_FIELDS,
    MAX_CLIENT_METADATA_BYTES,
    MAX_DISPLAY_NAME_CHARS,
    MAX_SECTION_ITEMS,
    CreateFieldSpec,
    CreateMetadata,
)
from application.work_items.errors import (
    ClientMetadataRejectedError,
    TemporarilyUnavailableError,
)
from application.work_items.models import (
    MAX_REFERENCE_CHARS,
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    ProjectConfiguration,
    ProviderOption,
    Section,
    _reference,
)

_ROOT_KEYS = frozenset(
    {
        "schema_version",
        "provider_kind",
        "project",
        "work_item_type",
        "work_item_types",
        "fields",
        "assignable_users",
        "components",
        "link_types",
    }
)
_OPTION_KEYS = frozenset(
    {"provider_key", "display_name", "kind", "provider_metadata"}
)
_FIELD_KEYS = frozenset(
    {
        "provider_key",
        "display_name",
        "kind",
        "required",
        "has_default",
        "allowed_values",
        "allowed_values_mode",
        "allowed_values_truncated",
        "custom",
        "is_assignee",
        "provider_metadata",
    }
)
_USER_KEYS = frozenset({"provider_key", "display_name", "active"})
_SECRET_KEY_FRAGMENTS = (
    "token",
    "secret",
    "password",
    "passwd",
    "authorization",
    "auth",
    "cookie",
    "apikey",
    "credential",
    "session",
    "bearer",
)
_ALLOWED_MODES = frozenset({"inline", "search_required", "none"})
_ASSIGNEE_FIELD_KEY = "assignee"


def map_native_create_metadata(
    provider_kind: str,
    project_config: ProjectConfiguration,
    create_config: CreateConfiguration,
) -> CreateMetadata:
    """Lift successful #410 project+create configs into CreateMetadata.

    Raises:
        TemporarilyUnavailableError: Project refs disagree, or the create type is
            absent from a supported, untruncated types section.
    """
    if project_config.project != create_config.project:
        raise TemporarilyUnavailableError()
    type_key = create_config.work_item_type.provider_key
    types = project_config.work_item_types
    if types.supported and not types.truncated:
        if not any(item.provider_key == type_key for item in types.items):
            raise TemporarilyUnavailableError()
    fields = Section(
        supported=create_config.fields.supported,
        items=tuple(_map_field(field) for field in create_config.fields.items),
        truncated=create_config.fields.truncated,
    )
    return CreateMetadata(
        provenance="native_discovery",
        schema_version=None,
        provider_kind=provider_kind,
        project=project_config.project,
        work_item_type=type_key,
        work_item_types=types,
        fields=fields,
        assignable_users=create_config.assignable_users,
        components=project_config.components,
        link_types=project_config.link_types,
        relationships_supported=project_config.link_types.supported,
    )


def parse_client_supplied_create_metadata(raw: str | bytes) -> CreateMetadata:
    """Parse and bound client_supplied create metadata v1.

    Raises:
        ClientMetadataRejectedError: Oversized, malformed, too deep, unknown keys,
            credential-like content, or schema violations. Messages never echo input.
    """
    if isinstance(raw, bytes):
        size = len(raw)
        text: str | None = None
        raw_bytes = raw
    elif isinstance(raw, str):
        raw_bytes = raw.encode("utf-8")
        size = len(raw_bytes)
        text = raw
    else:
        raise ClientMetadataRejectedError()
    if size > MAX_CLIENT_METADATA_BYTES:
        raise ClientMetadataRejectedError()
    try:
        if text is None:
            text = raw_bytes.decode("utf-8")
        loaded = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise ClientMetadataRejectedError() from None
    if not isinstance(loaded, dict):
        raise ClientMetadataRejectedError()
    _walk_security(loaded, depth=0)
    _reject_unknown_keys(loaded, _ROOT_KEYS)
    schema_version = loaded.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        raise ClientMetadataRejectedError()
    if schema_version != CLIENT_SUPPLIED_SCHEMA_VERSION:
        raise ClientMetadataRejectedError()
    provider_kind = _req_ref(loaded, "provider_kind")
    project = _req_ref(loaded, "project")
    work_item_type = _req_ref(loaded, "work_item_type")
    types = _parse_options(
        loaded.get("work_item_types"),
        default_kind="work_item_type",
        cap=MAX_SECTION_ITEMS,
    )
    components = _parse_options(
        loaded.get("components"),
        default_kind="component",
        cap=MAX_SECTION_ITEMS,
    )
    link_types = _parse_options(
        loaded.get("link_types"),
        default_kind="link_type",
        cap=MAX_SECTION_ITEMS,
    )
    fields = _parse_fields(loaded.get("fields"))
    users = _parse_users(loaded.get("assignable_users"))
    if not any(item.provider_key == work_item_type for item in types.items):
        # Client may omit the selected type from the list; still require the list
        # be present. Matching is the validator's job — metadata must include the
        # section. Empty types section is allowed here.
        pass
    return CreateMetadata(
        provenance="client_supplied",
        schema_version=CLIENT_SUPPLIED_SCHEMA_VERSION,
        provider_kind=provider_kind,
        project=project,
        work_item_type=work_item_type,
        work_item_types=types,
        fields=fields,
        assignable_users=users,
        components=components,
        link_types=link_types,
        relationships_supported=link_types.supported,
    )


def _map_field(field: ConfigurationField) -> CreateFieldSpec:
    truncated = bool(field.provider_metadata.get("allowed_values_truncated"))
    return CreateFieldSpec(
        provider_key=field.provider_key,
        display_name=field.display_name,
        kind=field.kind,
        required=field.required,
        has_default=field.has_default,
        allowed_values=field.allowed_values,
        allowed_values_mode=field.allowed_values_mode,
        allowed_values_truncated=truncated,
        custom=field.custom,
        is_assignee=field.provider_key == _ASSIGNEE_FIELD_KEY,
    )


def _req_ref(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ClientMetadataRejectedError()
    try:
        return _reference(value, key)
    except Exception:
        raise ClientMetadataRejectedError() from None


def _display_name(value: object) -> str:
    if not isinstance(value, str):
        raise ClientMetadataRejectedError()
    cleaned = value.strip()
    if (
        not cleaned
        or len(cleaned) > MAX_DISPLAY_NAME_CHARS
        or not cleaned.isprintable()
    ):
        raise ClientMetadataRejectedError()
    return cleaned


def _req_bool(data: Mapping[str, Any], key: str, *, default: bool = False) -> bool:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, bool):
        raise ClientMetadataRejectedError()
    return value


def _parse_options(
    value: object,
    *,
    default_kind: str,
    cap: int,
) -> Section[ProviderOption]:
    if value is None:
        return Section.of(())
    if not isinstance(value, list):
        raise ClientMetadataRejectedError()
    if len(value) > cap:
        raise ClientMetadataRejectedError()
    items: list[ProviderOption] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ClientMetadataRejectedError()
        _reject_unknown_keys(entry, _OPTION_KEYS)
        if "provider_metadata" in entry:
            _walk_security(entry["provider_metadata"], depth=0)
        kind = entry.get("kind", default_kind)
        if not isinstance(kind, str) or not kind.strip():
            raise ClientMetadataRejectedError()
        items.append(
            ProviderOption(
                provider_key=_req_ref(entry, "provider_key"),
                display_name=_display_name(entry.get("display_name")),
                kind=kind.strip()[:MAX_REFERENCE_CHARS],
            )
        )
    return Section.of(tuple(items))


def _parse_fields(value: object) -> Section[CreateFieldSpec]:
    if value is None:
        return Section.of(())
    if not isinstance(value, list):
        raise ClientMetadataRejectedError()
    if len(value) > MAX_CLIENT_FIELDS:
        raise ClientMetadataRejectedError()
    items: list[CreateFieldSpec] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ClientMetadataRejectedError()
        _reject_unknown_keys(entry, _FIELD_KEYS)
        if "provider_metadata" in entry:
            _walk_security(entry["provider_metadata"], depth=0)
        mode = entry.get("allowed_values_mode", "none")
        if mode not in _ALLOWED_MODES:
            raise ClientMetadataRejectedError()
        allowed_raw = entry.get("allowed_values")
        allowed: tuple[ProviderOption, ...] | None
        if allowed_raw is None:
            allowed = None
        else:
            section = _parse_options(
                allowed_raw, default_kind="allowed_value", cap=MAX_ALLOWED_VALUES
            )
            allowed = section.items
        kind = entry.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            raise ClientMetadataRejectedError()
        items.append(
            CreateFieldSpec(
                provider_key=_req_ref(entry, "provider_key"),
                display_name=_display_name(entry.get("display_name")),
                kind=kind.strip()[:MAX_REFERENCE_CHARS],
                required=_req_bool(entry, "required"),
                has_default=_req_bool(entry, "has_default"),
                allowed_values=allowed,
                allowed_values_mode=mode,  # type: ignore[arg-type]
                allowed_values_truncated=_req_bool(entry, "allowed_values_truncated"),
                custom=_req_bool(entry, "custom"),
                is_assignee=_req_bool(entry, "is_assignee"),
            )
        )
    return Section.of(tuple(items))


def _parse_users(value: object) -> Section[AssignableUser]:
    if value is None:
        return Section.of(())
    if not isinstance(value, list):
        raise ClientMetadataRejectedError()
    if len(value) > MAX_ASSIGNABLE_USERS:
        raise ClientMetadataRejectedError()
    items: list[AssignableUser] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ClientMetadataRejectedError()
        _reject_unknown_keys(entry, _USER_KEYS)
        active = entry.get("active", True)
        if not isinstance(active, bool):
            raise ClientMetadataRejectedError()
        items.append(
            AssignableUser(
                provider_key=_req_ref(entry, "provider_key"),
                display_name=_display_name(entry.get("display_name")),
                active=active,
            )
        )
    return Section.of(tuple(items))


def _reject_unknown_keys(data: Mapping[str, Any], allowed: frozenset[str]) -> None:
    for key in data:
        if not isinstance(key, str) or key not in allowed:
            raise ClientMetadataRejectedError()
        _reject_secret_key(key)


def _normalize_key(key: str) -> str:
    return key.lower().replace("-", "").replace("_", "")


def _reject_secret_key(key: str) -> None:
    normalized = _normalize_key(key)
    if any(fragment in normalized for fragment in _SECRET_KEY_FRAGMENTS):
        raise ClientMetadataRejectedError()


def _reject_secret_string(value: str) -> None:
    """Reject credential-shaped free-form bag values, not ordinary labels."""
    stripped = value.lstrip()
    if stripped.startswith("Bearer ") and stripped[7:].strip():
        raise ClientMetadataRejectedError()
    if _looks_like_basic_auth(stripped):
        raise ClientMetadataRejectedError()


def _looks_like_basic_auth(value: str) -> bool:
    """True only for ``Basic`` + base64 that decodes to a ``user:password`` blob."""
    if not value.startswith("Basic "):
        return False
    token = value[6:].strip()
    if not token or any(ch.isspace() for ch in token):
        return False
    pad = (-len(token)) % 4
    try:
        decoded = base64.b64decode(token + ("=" * pad), validate=True)
    except (binascii.Error, ValueError):
        return False
    return b":" in decoded


def _walk_security(node: object, *, depth: int) -> None:
    if depth > MAX_CLIENT_DEPTH:
        raise ClientMetadataRejectedError()
    if isinstance(node, Mapping):
        if len(node) > MAX_SECTION_ITEMS:
            raise ClientMetadataRejectedError()
        for key, value in node.items():
            if not isinstance(key, str):
                raise ClientMetadataRejectedError()
            if len(key) > MAX_REFERENCE_CHARS:
                raise ClientMetadataRejectedError()
            _reject_secret_key(key)
            _walk_security(value, depth=depth + 1)
        return
    if isinstance(node, Sequence) and not isinstance(node, (str, bytes, bytearray)):
        if len(node) > MAX_SECTION_ITEMS:
            raise ClientMetadataRejectedError()
        for item in node:
            _walk_security(item, depth=depth + 1)
        return
    if isinstance(node, str):
        # Free-form bags are bounded by MAX_CLIENT_METADATA_BYTES, not display-name.
        if len(node) > MAX_CLIENT_METADATA_BYTES:
            raise ClientMetadataRejectedError()
        _reject_secret_string(node)
        return
    if isinstance(node, bool | int | float) or node is None:
        return
    raise ClientMetadataRejectedError()
