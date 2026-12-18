"""Detect keyword×location deltas between two OpenAPI documents.

Used to fail closed when a changed pair is absent from the generated
coverage matrix. Parse failures count as a miss.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from infrastructure.contract_change.coverage import coverage_status
from infrastructure.contract_change.opaque import load_document

_OPS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)
_SCHEMA_KEYWORDS = (
    "type",
    "format",
    "pattern",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "default",
    "enum",
    "nullable",
    "readOnly",
    "writeOnly",
    "const",
    "multipleOf",
    "uniqueItems",
    "additionalProperties",
)
_PARAM_IN_TO_LOCATION = {
    "query": "query_parameter_schema",
    "header": "header_parameter_schema",
    "path": "path_parameter_schema",
    "cookie": "cookie_parameter_schema",
}


def coverage_miss_for_specs(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """True when a changed pair is unknown, or the documents cannot be parsed."""
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return True
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return True
    for location, keyword in _changed_pairs(baseline, candidate):
        if coverage_status(keyword, location) == "unknown":
            return True
    return False


def _changed_pairs(baseline: dict, candidate: dict) -> Iterator[tuple[str, str]]:
    left_paths = baseline.get("paths") if isinstance(baseline.get("paths"), dict) else {}
    right_paths = (
        candidate.get("paths") if isinstance(candidate.get("paths"), dict) else {}
    )
    if set(left_paths) - set(right_paths):
        yield ("path", "removed")
    if set(right_paths) - set(left_paths):
        yield ("path", "added")
    if _canonical(baseline.get("servers")) != _canonical(candidate.get("servers")):
        yield ("servers", "url")
    if _canonical(baseline.get("security")) != _canonical(candidate.get("security")):
        yield ("security", "removed")
    for path in set(left_paths) & set(right_paths):
        left_item = left_paths[path]
        right_item = right_paths[path]
        if not isinstance(left_item, dict) or not isinstance(right_item, dict):
            continue
        yield from _path_item_pairs(left_item, right_item)


def _path_item_pairs(left: dict, right: dict) -> Iterator[tuple[str, str]]:
    yield from _parameter_list_pairs(left.get("parameters"), right.get("parameters"))
    for op in _OPS:
        if op not in left or op not in right:
            continue
        left_op, right_op = left[op], right[op]
        if not isinstance(left_op, dict) or not isinstance(right_op, dict):
            continue
        yield from _operation_pairs(left_op, right_op)


def _operation_pairs(left: dict, right: dict) -> Iterator[tuple[str, str]]:
    if _canonical(left.get("security")) != _canonical(right.get("security")):
        yield ("security", "removed")
    yield from _parameter_list_pairs(left.get("parameters"), right.get("parameters"))
    left_body, right_body = left.get("requestBody"), right.get("requestBody")
    if isinstance(left_body, dict) and isinstance(right_body, dict):
        if left_body.get("required") != right_body.get("required"):
            yield ("request_body", "required")
        yield from _content_schema_pairs(
            left_body.get("content"),
            right_body.get("content"),
            root_location="body_root_schema",
            property_location="request_property",
        )
    left_res = left.get("responses") if isinstance(left.get("responses"), dict) else {}
    right_res = right.get("responses") if isinstance(right.get("responses"), dict) else {}
    if set(left_res) - set(right_res):
        yield ("response_status", "removed")
    for code in set(left_res) & set(right_res):
        left_r, right_r = left_res[code], right_res[code]
        if not isinstance(left_r, dict) or not isinstance(right_r, dict):
            continue
        yield from _content_schema_pairs(
            left_r.get("content"),
            right_r.get("content"),
            root_location="response_body_schema",
            property_location="response_property",
        )
        yield from _header_pairs(left_r.get("headers"), right_r.get("headers"))


def _parameter_list_pairs(left: object, right: object) -> Iterator[tuple[str, str]]:
    left_map = _param_map(left)
    right_map = _param_map(right)
    if set(left_map) - set(right_map):
        yield ("parameter", "removed")
    for key in set(left_map) & set(right_map):
        left_p, right_p = left_map[key], right_map[key]
        location = _PARAM_IN_TO_LOCATION.get(key[0], "query_parameter_schema")
        if left_p.get("explode") != right_p.get("explode"):
            yield ("query_parameter", "explode")
        if left_p.get("style") != right_p.get("style"):
            yield ("query_parameter", "style")
        yield from _schema_pairs(left_p.get("schema"), right_p.get("schema"), location)


def _header_pairs(left: object, right: object) -> Iterator[tuple[str, str]]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return
    for name in set(left) & set(right):
        left_h, right_h = left[name], right[name]
        if isinstance(left_h, dict) and isinstance(right_h, dict):
            yield from _schema_pairs(
                left_h.get("schema"), right_h.get("schema"), "response_header_schema"
            )


def _content_schema_pairs(
    left: object,
    right: object,
    *,
    root_location: str,
    property_location: str,
) -> Iterator[tuple[str, str]]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return
    for media in set(left) & set(right):
        left_m, right_m = left[media], right[media]
        if not isinstance(left_m, dict) or not isinstance(right_m, dict):
            continue
        yield from _schema_pairs(left_m.get("schema"), right_m.get("schema"), root_location)
        left_schema = left_m.get("schema")
        right_schema = right_m.get("schema")
        if isinstance(left_schema, dict) and isinstance(right_schema, dict):
            left_props = left_schema.get("properties")
            right_props = right_schema.get("properties")
            if isinstance(left_props, dict) and isinstance(right_props, dict):
                for name in set(left_props) & set(right_props):
                    yield from _schema_pairs(
                        left_props[name], right_props[name], property_location
                    )


def _schema_pairs(
    left: object, right: object, location: str
) -> Iterator[tuple[str, str]]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return
    for keyword in _SCHEMA_KEYWORDS:
        if left.get(keyword) != right.get(keyword):
            yield (location, keyword)
    left_items, right_items = left.get("items"), right.get("items")
    if isinstance(left_items, dict) and isinstance(right_items, dict):
        if left_items.get("type") != right_items.get("type"):
            yield (location, "items.type")


def _param_map(params: object) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if not isinstance(params, list):
        return out
    for item in params:
        if not isinstance(item, dict):
            continue
        name, location = item.get("name"), item.get("in")
        if isinstance(name, str) and isinstance(location, str):
            out[(location, name)] = item
    return out


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
