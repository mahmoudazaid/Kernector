"""Prepare engine input copies that restore lifecycle-silenced findings.

oasdiff hides findings on ``draft``/``alpha`` operations and on deprecated
elements removed after ``x-sunset``. Opaque and coverage detectors still
read the original normalized bytes.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from infrastructure.contract_change.opaque import load_document
from infrastructure.contract_change.pairing import (
    AmbiguousPairing,
    pair_map_keys,
    pair_media_type_keys,
    parameter_identity,
    path_parameter_slots,
    path_template_key,
)

_OPS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)
_SILENCING_STABILITY = frozenset({"draft", "alpha"})
_DEFAULT_31_DIALECT = "https://spec.openapis.org/oas/3.1/dialect/base"


def engine_compare_copies(baseline_raw: bytes, candidate_raw: bytes) -> tuple[bytes, bytes]:
    """Return engine-only copies with lifecycle silencers removed.

    Args:
        baseline_raw (bytes): Original baseline normalized bytes.
        candidate_raw (bytes): Original candidate normalized bytes.

    Returns:
        tuple[bytes, bytes]: Copies for the engine. Original bytes are
        returned unchanged when a document cannot be parsed.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return baseline_raw, candidate_raw
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return baseline_raw, candidate_raw
    left = json.loads(json.dumps(baseline))
    right = json.loads(json.dumps(candidate))
    _strip_silencing_stability_pair(left, right)
    _strip_past_sunset_on_removed_elements(left, right)
    _strip_past_sunset_on_removed_elements(right, left)
    return _dump(left), _dump(right)


def schema_contract_differs(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """Return whether OpenAPI major/minor version or JSON Schema dialect changed.

    Patch releases do not change keyword meaning. An omitted OpenAPI 3.1
    dialect is treated as the default base dialect.

    Args:
        baseline_raw (bytes): Baseline normalized bytes.
        candidate_raw (bytes): Candidate normalized bytes.

    Returns:
        bool: True when major/minor version or dialect differ, or either
        document cannot be parsed.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return True
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return True
    return (
        _major_minor(baseline.get("openapi")) != _major_minor(candidate.get("openapi"))
        or baseline.get("swagger") != candidate.get("swagger")
        or _effective_dialect(baseline) != _effective_dialect(candidate)
    )


def _dump(document: dict) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _major_minor(version: object) -> object:
    if not isinstance(version, str):
        return version
    parts = version.strip().split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return (parts[0], parts[1])
    return version


def _effective_dialect(document: dict) -> object:
    dialect = document.get("jsonSchemaDialect")
    openapi = document.get("openapi")
    if dialect is None and isinstance(openapi, str) and openapi.startswith("3.1"):
        return _DEFAULT_31_DIALECT
    return dialect


def _strip_silencing_stability_pair(source: dict, other: dict) -> None:
    """Strip draft/alpha only when the source operation already silences findings."""
    source_paths = source.get("paths") if isinstance(source.get("paths"), dict) else {}
    other_paths = other.get("paths") if isinstance(other.get("paths"), dict) else {}
    try:
        shared, removed, _added = pair_map_keys(
            source_paths, other_paths, path_template_key
        )
    except AmbiguousPairing:
        return
    paired = {left: right for left, right in shared}
    for path in removed:
        item = _live_object(source_paths.get(path), source)
        if isinstance(item, dict):
            _strip_silencing_operations(item)
    for left_path, right_path in paired.items():
        left_item = _live_object(source_paths.get(left_path), source)
        right_item = _live_object(other_paths.get(right_path), other)
        if not isinstance(left_item, dict):
            continue
        for op in _OPS:
            left_op = left_item.get(op)
            if not isinstance(left_op, dict) or not _operation_silences(left_op):
                continue
            left_op.pop("x-stability-level", None)
            if isinstance(right_item, dict):
                right_op = right_item.get(op)
                if isinstance(right_op, dict):
                    right_op.pop("x-stability-level", None)


def _strip_silencing_operations(item: dict) -> None:
    for op in _OPS:
        operation = item.get(op)
        if isinstance(operation, dict) and _operation_silences(operation):
            operation.pop("x-stability-level", None)


def _operation_silences(operation: dict) -> bool:
    level = operation.get("x-stability-level")
    return isinstance(level, str) and level.lower() in _SILENCING_STABILITY


def _strip_past_sunset_on_removed_elements(source: dict, other: dict) -> None:
    source_paths = source.get("paths") if isinstance(source.get("paths"), dict) else {}
    other_paths = other.get("paths") if isinstance(other.get("paths"), dict) else {}
    try:
        shared, removed, _added = pair_map_keys(
            source_paths, other_paths, path_template_key
        )
    except AmbiguousPairing:
        return
    paired = {left: right for left, right in shared}
    for path in removed:
        item = _live_object(source_paths.get(path), source)
        if isinstance(item, dict):
            _strip_past_sunset(item)
            _strip_removed_path_item(item, None, source, other, path, None)
    for left_path, right_path in paired.items():
        left_item = _live_object(source_paths.get(left_path), source)
        right_item = _live_object(other_paths.get(right_path), other)
        if not isinstance(left_item, dict) or not isinstance(right_item, dict):
            continue
        _strip_removed_path_item(
            left_item, right_item, source, other, left_path, right_path
        )


def _strip_removed_path_item(
    left_item: dict,
    right_item: dict | None,
    left_root: dict,
    right_root: dict,
    left_path: str,
    right_path: str | None,
) -> None:
    right = right_item if isinstance(right_item, dict) else {}
    _strip_removed_parameters(
        left_item.get("parameters"),
        right.get("parameters"),
        left_root,
        right_root,
        left_path,
        right_path,
    )
    for op in _OPS:
        if op not in left_item:
            continue
        left_op = left_item.get(op)
        if not isinstance(left_op, dict):
            continue
        if op not in right:
            _strip_past_sunset(left_op)
            _strip_operation_contents(left_op, None, left_root, right_root)
            continue
        right_op = right.get(op)
        if not isinstance(right_op, dict):
            continue
        _strip_removed_parameters(
            _merged(left_item.get("parameters"), left_op.get("parameters")),
            _merged(right.get("parameters"), right_op.get("parameters")),
            left_root,
            right_root,
            left_path,
            right_path,
        )
        _strip_operation_contents(left_op, right_op, left_root, right_root)


def _strip_operation_contents(
    left_op: dict,
    right_op: dict | None,
    left_root: dict,
    right_root: dict,
) -> None:
    right = right_op if isinstance(right_op, dict) else {}
    left_body = _live_object(left_op.get("requestBody"), left_root)
    right_body = _live_object(right.get("requestBody"), right_root)
    _strip_removed_content_schemas(left_body, right_body, left_root, right_root)
    left_res = left_op.get("responses") if isinstance(left_op.get("responses"), dict) else {}
    right_res = right.get("responses") if isinstance(right.get("responses"), dict) else {}
    for code, left_response in left_res.items():
        left_r = _live_object(left_response, left_root)
        right_r = _live_object(right_res.get(code), right_root) if code in right_res else None
        if not isinstance(left_r, dict):
            continue
        if not isinstance(right_r, dict):
            _strip_schema_tree(left_r, left_root)
            continue
        _strip_removed_headers(
            left_r.get("headers"), right_r.get("headers"), left_root, right_root
        )
        _strip_removed_content_schemas(left_r, right_r, left_root, right_root)


def _strip_removed_content_schemas(
    left_holder: object,
    right_holder: object,
    left_root: dict,
    right_root: dict,
) -> None:
    if not isinstance(left_holder, dict):
        return
    left_content = left_holder.get("content")
    right_content = (
        right_holder.get("content") if isinstance(right_holder, dict) else None
    )
    if not isinstance(left_content, dict):
        return
    right_map = right_content if isinstance(right_content, dict) else {}
    try:
        shared, removed, _added = pair_media_type_keys(left_content, right_map)
    except AmbiguousPairing:
        return
    paired = {left: right for left, right in shared}
    for media in removed:
        media_obj = left_content.get(media)
        if isinstance(media_obj, dict):
            _strip_removed_schema(media_obj.get("schema"), None, left_root, right_root)
    for left_media, right_media in paired.items():
        left_media_obj = left_content.get(left_media)
        right_media_obj = right_map.get(right_media)
        if isinstance(left_media_obj, dict) and isinstance(right_media_obj, dict):
            _strip_removed_schema(
                left_media_obj.get("schema"),
                right_media_obj.get("schema"),
                left_root,
                right_root,
            )


def _strip_removed_headers(
    left: object, right: object, left_root: dict, right_root: dict
) -> None:
    if not isinstance(left, dict):
        return
    right_map = right if isinstance(right, dict) else {}
    try:
        shared, removed, _added = pair_map_keys(left, right_map, lambda name: name.lower())
    except AmbiguousPairing:
        return
    for name in removed:
        header = _live_object(left.get(name), left_root)
        if isinstance(header, dict):
            _strip_past_sunset(header)
    paired = {left_name: right_name for left_name, right_name in shared}
    for left_name, right_name in paired.items():
        left_h = _live_object(left.get(left_name), left_root)
        right_h = _live_object(right_map.get(right_name), right_root)
        if isinstance(left_h, dict) and isinstance(right_h, dict):
            _strip_removed_schema(
                left_h.get("schema"), right_h.get("schema"), left_root, right_root
            )


def _strip_removed_parameters(
    left: object,
    right: object,
    left_root: dict,
    right_root: dict,
    left_path: str,
    right_path: str | None,
) -> None:
    left_map = _parameter_map(left, left_root, left_path)
    right_map = _parameter_map(right, right_root, right_path or "")
    for key, left_param in left_map.items():
        if key not in right_map:
            _strip_past_sunset(left_param)
            _strip_removed_schema(
                left_param.get("schema"), None, left_root, right_root
            )
            continue
        _strip_removed_schema(
            left_param.get("schema"),
            right_map[key].get("schema"),
            left_root,
            right_root,
        )


def _parameter_map(
    params: object, root: dict, path: str
) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if not isinstance(params, list):
        return out
    slots = path_parameter_slots(path)
    for item in params:
        resolved = _live_object(item, root)
        if not isinstance(resolved, dict):
            continue
        name, location = resolved.get("name"), resolved.get("in")
        if isinstance(name, str) and isinstance(location, str):
            out[parameter_identity(location, name, path_slots=slots)] = resolved
    return out


def _strip_removed_schema(
    left: object,
    right: object,
    left_root: dict,
    right_root: dict,
    seen: set[int] | None = None,
) -> None:
    if seen is None:
        seen = set()
    left_live = _live_object(left, left_root)
    if not isinstance(left_live, dict):
        return
    marker = id(left_live)
    if marker in seen:
        return
    seen.add(marker)
    right_live = _live_object(right, right_root) if right is not None else None
    left_props = left_live.get("properties")
    right_props = (
        right_live.get("properties") if isinstance(right_live, dict) else None
    )
    if isinstance(left_props, dict):
        right_map = right_props if isinstance(right_props, dict) else {}
        for name, left_prop in left_props.items():
            live_prop = _live_object(left_prop, left_root)
            if name not in right_map:
                if isinstance(live_prop, dict):
                    _strip_past_sunset(live_prop)
                    _strip_schema_tree(live_prop, left_root)
                continue
            _strip_removed_schema(
                left_prop, right_map.get(name), left_root, right_root, seen
            )
    if left_live.get("items") is not None:
        right_items = right_live.get("items") if isinstance(right_live, dict) else None
        _strip_removed_schema(
            left_live.get("items"), right_items, left_root, right_root, seen
        )
    for combinator in ("allOf", "anyOf", "oneOf"):
        left_members = left_live.get(combinator)
        right_members = (
            right_live.get(combinator) if isinstance(right_live, dict) else None
        )
        if not isinstance(left_members, list):
            continue
        right_list = right_members if isinstance(right_members, list) else []
        for index, member in enumerate(left_members):
            other = right_list[index] if index < len(right_list) else None
            _strip_removed_schema(member, other, left_root, right_root, seen)


def _strip_schema_tree(node: object, root: dict, seen: set[int] | None = None) -> None:
    if seen is None:
        seen = set()
    live = _live_object(node, root)
    if not isinstance(live, dict):
        return
    marker = id(live)
    if marker in seen:
        return
    seen.add(marker)
    _strip_past_sunset(live)
    props = live.get("properties")
    if isinstance(props, dict):
        for child in props.values():
            _strip_schema_tree(child, root, seen)
    if live.get("items") is not None:
        _strip_schema_tree(live.get("items"), root, seen)


def _merged(path_parameters: object, operation_parameters: object) -> list:
    merged: list = []
    if isinstance(path_parameters, list):
        merged.extend(path_parameters)
    if isinstance(operation_parameters, list):
        merged.extend(operation_parameters)
    return merged


def _live_object(node: object, root: dict) -> object:
    seen: set[str] = set()
    current = node
    while isinstance(current, dict) and isinstance(current.get("$ref"), str):
        ref = current["$ref"]
        if not ref.startswith("#/") or ref in seen:
            break
        seen.add(ref)
        cursor: object = root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(cursor, dict) or part not in cursor:
                return current
            cursor = cursor[part]
        current = cursor
    return current


def _strip_past_sunset(node: dict) -> None:
    sunset = node.get("x-sunset")
    if sunset is None:
        return
    if _sunset_passed(sunset):
        node.pop("x-sunset", None)
        node.pop("deprecated", None)


def _sunset_passed(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    text = value.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text) <= datetime.now(timezone.utc).date()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed <= datetime.now(timezone.utc)
    except ValueError:
        return True
