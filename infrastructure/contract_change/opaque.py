"""Opaque-surface comparison promoted from the #735 spike (ADR 0021 D8).

Shared-element residual fields are compared pairwise with visited ``$ref``
pairs. Expansion of every path through mutual refs is not used. A work and
time limit fail closed (``opaque_surfaces_differ`` returns ``None``).
Text-only fields and new endpoints or properties are ignored. A mismatch
means oasdiff can miss a real delta.
"""

from __future__ import annotations

import hashlib
import json
import time

from infrastructure.contract_change.pairing import (
    AmbiguousPairing,
    header_key,
    media_type_key,
    media_type_parameters,
    pair_map_keys,
    pair_media_type_keys,
    parameter_identity,
    path_parameter_slots,
    path_template_key,
)

_VISIT_LIMIT = 1_000_000
_TIME_LIMIT_SECONDS = 2.0


class _OpaqueLimit(Exception):
    """Raised when residual comparison exceeds its work or time budget."""


class _Budget:
    def __init__(self) -> None:
        self.visits = 0
        self.deadline = time.monotonic() + _TIME_LIMIT_SECONDS

    def tick(self) -> None:
        self.visits += 1
        if self.visits > _VISIT_LIMIT or time.monotonic() > self.deadline:
            raise _OpaqueLimit


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_document(raw: bytes) -> object:
    """Parse JSON, falling back to YAML when PyYAML is installed."""
    text = raw.decode("utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ValueError("not JSON and PyYAML unavailable") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"yaml parse error: {exc}") from exc


# Text/metadata ignored when comparing shared residual surfaces.
_TEXT_ONLY_KEYS = frozenset(
    {
        "description",
        "summary",
        "title",
        "example",
        "examples",
        "externalDocs",
        "tags",
        "deprecated",
    }
)
# Name-keyed maps on objects (not on free-form property names).
_MAP_CONTAINERS = frozenset(
    {
        "paths",
        "properties",
        "schemas",
        "headers",
        "securitySchemes",
        "definitions",
        "webhooks",
        "responses",
        "requestBodies",
    }
)
# Name-keyed maps that exact residual compare must not treat as text keys.
_EXACT_NAME_MAPS = _MAP_CONTAINERS | frozenset(
    {
        "patternProperties",
        "dependentSchemas",
        "dependentRequired",
        "$defs",
        "callbacks",
        "content",
        "encoding",
        "links",
        "mapping",
        "variables",
        "parameters",
    }
)
_LITERAL_VALUE_KEYS = frozenset({"const", "enum", "default"})
_LINK_LITERAL_KEYS = frozenset({"requestBody", "parameters"})
_PATH_OPERATIONS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)
# Fields oasdiff generally covers. Reverse allowlist: anything else on a shared
# element is residual. Covered *leaves* are ignored; we only walk covered
# containers to find nested residual fields.
_OASDIFF_CHECKED_KEYS = frozenset(
    {
        "openapi",
        "swagger",
        "info",
        "jsonSchemaDialect",
        "version",
        "contact",
        "license",
        "termsOfService",
        "type",
        "format",
        "required",
        "items",
        "additionalProperties",
        "allOf",
        "oneOf",
        "anyOf",
        "enum",
        "default",
        "nullable",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minProperties",
        "maxProperties",
        "requestBody",
        "responses",
        "schema",
        "security",
        "operationId",
        "name",
        "in",
        "$ref",
        "ref",
        "parameters",
        "components",
        *_MAP_CONTAINERS,
        *_PATH_OPERATIONS,
    }
)


# oasdiff reports these on a parameter's root schema but never below it.
_SCHEMA_LIMITS = frozenset(
    {
        "default",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minProperties",
        "maxProperties",
    }
)


def _param_key(
    param: object, path_slots: dict[str, str] | None = None
) -> tuple[str, str] | None:
    if not isinstance(param, dict):
        return None
    name = param.get("name")
    location = param.get("in")
    if isinstance(name, str) and isinstance(location, str):
        return parameter_identity(location, name, path_slots=path_slots)
    return None


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def json_values_differ(left: object, right: object) -> bool:
    """Return whether two JSON values differ under JSON Schema equality.

    Booleans stay distinct from numbers, including inside lists and objects.
    ``1`` and ``1.0`` stay equal. ``1`` and ``true`` do not.

    Args:
        left (object): Baseline JSON value.
        right (object): Candidate JSON value.

    Returns:
        bool: ``True`` when the values are not JSON-equal.
    """
    if isinstance(left, bool) or isinstance(right, bool):
        return not (isinstance(left, bool) and isinstance(right, bool) and left == right)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left != right
    if isinstance(left, dict) and isinstance(right, dict):
        if left.keys() != right.keys():
            return True
        return any(json_values_differ(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return True
        return any(
            json_values_differ(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=True)
        )
    if type(left) is not type(right):
        return True
    return left != right


def _is_param_list(node: object) -> bool:
    if not isinstance(node, list) or not node:
        return False
    return all(
        isinstance(item, dict)
        and (("in" in item and "name" in item) or "$ref" in item)
        for item in node
    )


def _looks_like_parameter(node: object) -> bool:
    return isinstance(node, dict) and "in" in node and "name" in node


def _resolve_local_component_ref(node: object, root: object | None) -> object:
    """Resolve ``#/components/<group>/<name>`` against ``root`` when possible."""
    if not isinstance(node, dict) or root is None or not isinstance(root, dict):
        return node
    ref = node.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/components/"):
        return node
    parts = ref[2:].split("/")  # components / group / name ...
    if len(parts) < 3 or parts[0] != "components":
        return node
    cursor: object = root
    for part in parts:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(cursor, dict) or part not in cursor:
            return node
        cursor = cursor[part]
    return cursor if isinstance(cursor, dict) else node


def _siblings(node: dict) -> dict:
    """Keywords written next to ``$ref`` (they apply in OpenAPI 3.1)."""
    return {
        key: value
        for key, value in node.items()
        if key != "$ref" and key not in _TEXT_ONLY_KEYS and not str(key).startswith("x-")
    }


def _deref(node: object, root: object | None) -> object:
    """Follow local component refs to the end, keeping sibling keywords."""
    seen: set[str] = set()
    while isinstance(node, dict) and isinstance(node.get("$ref"), str):
        if node["$ref"] in seen:
            break
        seen.add(node["$ref"])
        target = _resolve_local_component_ref(node, root)
        if target is node or not isinstance(target, dict):
            break
        node = {**target, **_siblings(node)}
    return node


def _pair_members(
    left: list, right: list, budget: _Budget | None = None
) -> list[tuple[object, object]]:
    """Pair oneOf/anyOf/allOf members: equal ones first, the rest by position."""
    used = [False] * len(right)
    index: dict[str, list[int]] = {}
    for position, member in enumerate(right):
        if budget is not None:
            budget.tick()
        index.setdefault(_canonical(member), []).append(position)
    rest_left = []
    for member in left:
        if budget is not None:
            budget.tick()
        slots = index.get(_canonical(member))
        if slots:
            used[slots.pop(0)] = True
        else:
            rest_left.append(member)
    rest_right = [right[position] for position, taken in enumerate(used) if not taken]
    return list(zip(rest_left, rest_right))


def _nested_limits_differ(
    left: object,
    right: object,
    *,
    root_base: object | None,
    root_cand: object | None,
    seen: set[tuple[object, ...]],
    budget: _Budget,
    nested: bool = False,
) -> bool:
    """Limits below a parameter's root schema, compared pairwise."""
    budget.tick()
    if isinstance(left, dict) and isinstance(right, dict):
        left_ref, right_ref = left.get("$ref"), right.get("$ref")
        if isinstance(left_ref, str) and isinstance(right_ref, str):
            pair = (
                "nested",
                nested,
                _ref_with_siblings_id(left),
                _ref_with_siblings_id(right),
            )
            if pair in seen:
                return False
            seen.add(pair)
    left = _deref(left, root_base)
    right = _deref(right, root_cand)
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    if nested and any(
        json_values_differ(left.get(key), right.get(key)) for key in _SCHEMA_LIMITS
    ):
        return True
    pairs = [(left.get(key), right.get(key)) for key in ("items", "additionalProperties")]
    left_props, right_props = left.get("properties"), right.get("properties")
    if isinstance(left_props, dict) and isinstance(right_props, dict):
        pairs += [(left_props[n], right_props[n]) for n in set(left_props) & set(right_props)]
    for key in ("allOf", "oneOf", "anyOf"):
        if isinstance(left.get(key), list) and isinstance(right.get(key), list):
            pairs += _pair_members(left[key], right[key], budget)
    return any(
        _nested_limits_differ(
            a,
            b,
            root_base=root_base,
            root_cand=root_cand,
            seen=seen,
            budget=budget,
            nested=True,
        )
        for a, b in pairs
    )


def _param_map(
    params: object, root: object | None, path: str = ""
) -> dict[tuple[str, str], object]:
    out: dict[tuple[str, str], object] = {}
    if not isinstance(params, list):
        return out
    slots = path_parameter_slots(path) if path else None
    for item in params:
        resolved = _deref(item, root)
        key = _param_key(resolved, slots)
        if key is not None:
            out[key] = resolved
    return out


def _exact_residual_differ(
    left: object,
    right: object,
    *,
    root_base: object | None,
    root_cand: object | None,
    seen: set[tuple[object, ...]],
    budget: _Budget,
    as_map: bool = False,
    link_object: bool = False,
) -> bool:
    """Pairwise exact compare of residual values, remembering visited ref pairs."""
    budget.tick()
    if isinstance(left, dict) and isinstance(right, dict):
        if as_map:
            if set(left) != set(right):
                return True
            return any(
                _exact_residual_differ(
                    left[name],
                    right[name],
                    root_base=root_base,
                    root_cand=root_cand,
                    seen=seen,
                    budget=budget,
                    link_object=link_object,
                )
                for name in left
            )
        left_ref, right_ref = left.get("$ref"), right.get("$ref")
        if isinstance(left_ref, str) and isinstance(right_ref, str):
            pair = (
                "exact",
                _ref_with_siblings_id(left),
                _ref_with_siblings_id(right),
            )
            if pair in seen:
                return _canonical(_siblings(left)) != _canonical(_siblings(right))
            seen.add(pair)
        left = _deref(left, root_base)
        right = _deref(right, root_cand)
        if not isinstance(left, dict) or not isinstance(right, dict):
            return _canonical(left) != _canonical(right)
        left_keys = {
            key
            for key in left
            if key not in _TEXT_ONLY_KEYS and not str(key).startswith("x-")
        }
        right_keys = {
            key
            for key in right
            if key not in _TEXT_ONLY_KEYS and not str(key).startswith("x-")
        }
        if left_keys != right_keys:
            return True
        for key in left_keys:
            if key in _LITERAL_VALUE_KEYS or (
                link_object and key in _LINK_LITERAL_KEYS
            ):
                if json_values_differ(left[key], right[key]):
                    return True
                continue
            if key in _EXACT_NAME_MAPS and isinstance(left[key], dict) and isinstance(
                right[key], dict
            ):
                if _exact_residual_differ(
                    left[key],
                    right[key],
                    root_base=root_base,
                    root_cand=root_cand,
                    seen=seen,
                    budget=budget,
                    as_map=True,
                    link_object=key == "links",
                ):
                    return True
                continue
            if _exact_residual_differ(
                left[key],
                right[key],
                root_base=root_base,
                root_cand=root_cand,
                seen=seen,
                budget=budget,
            ):
                return True
        return False
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return True
        return any(
            _exact_residual_differ(
                left_item,
                right_item,
                root_base=root_base,
                root_cand=root_cand,
                seen=seen,
                budget=budget,
            )
            for left_item, right_item in zip(left, right, strict=True)
        )
    return json_values_differ(left, right)


def _ref_with_siblings_id(node: dict) -> str:
    """Stable identity for a ``$ref`` node including OpenAPI 3.1 siblings."""
    ref = node.get("$ref")
    return _canonical({"$ref": ref, **_siblings(node)})


def _residual_projection(node: object) -> object:
    """Project one tree to residual fields only (for per-doc digest / drift)."""
    if isinstance(node, list):
        if _is_param_list(node):
            return [
                _residual_projection(item)
                for item in sorted(
                    (i for i in node if _param_key(i) is not None or "$ref" in i),
                    key=lambda i: _param_key(i) or ("", str(i.get("$ref", ""))),
                )
            ]
        return [_residual_projection(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, object] = {}
    for key, value in node.items():
        if key in _TEXT_ONLY_KEYS or (isinstance(key, str) and key.startswith("x-")):
            continue
        if key in _MAP_CONTAINERS or key in _PATH_OPERATIONS or key == "components":
            if isinstance(value, dict):
                out[key] = {
                    child: _residual_projection(child_val)
                    for child, child_val in sorted(value.items())
                }
            else:
                out[key] = _residual_projection(value)
            continue
        if key == "content":
            out[key] = value
            continue
        if key == "parameters" and _is_param_list(value):
            out[key] = _residual_projection(value)
            continue
        if key == "parameters" and isinstance(value, dict):
            out[key] = {
                name: _residual_projection(item)
                for name, item in sorted(value.items())
            }
            continue
        if key in _OASDIFF_CHECKED_KEYS:
            projected = _residual_projection(value)
            if projected not in ({}, []):
                out[key] = projected
            continue
        out[key] = value
    return out


def _merge_parameter_lists(path_parameters: object, operation_parameters: object) -> list:
    merged: list = []
    if isinstance(path_parameters, list):
        merged.extend(path_parameters)
    if isinstance(operation_parameters, list):
        merged.extend(operation_parameters)
    return merged


def _align_path_parameters(item: object, path: str, root: object | None) -> object:
    """Rename path parameters to template positions so renames still pair."""
    resolved = _deref(item, root)
    if not isinstance(resolved, dict):
        return item
    slots = path_parameter_slots(path)
    out = dict(resolved)
    out["parameters"] = _rewrite_path_parameter_names(
        out.get("parameters"), slots, root
    )
    for op in _PATH_OPERATIONS:
        operation = out.get(op)
        if not isinstance(operation, dict):
            continue
        copied = dict(operation)
        copied["parameters"] = _rewrite_path_parameter_names(
            copied.get("parameters"), slots, root
        )
        out[op] = copied
    return out


def _rewrite_path_parameter_names(
    params: object, slots: dict[str, str], root: object | None
) -> object:
    if not isinstance(params, list):
        return params
    rewritten: list[object] = []
    for item in params:
        resolved = _deref(item, root)
        if (
            isinstance(resolved, dict)
            and resolved.get("in") == "path"
            and isinstance(resolved.get("name"), str)
            and resolved["name"] in slots
        ):
            copied = dict(resolved)
            copied["name"] = f"__path_slot_{slots[resolved['name']]}"
            rewritten.append(copied)
            continue
        rewritten.append(item)
    return rewritten


def _path_item_with_merged_parameters(item: object) -> object:
    """Copy a path item so each operation sees inherited path parameters."""
    if not isinstance(item, dict):
        return item
    path_parameters = item.get("parameters")
    out = dict(item)
    for op in _PATH_OPERATIONS:
        operation = out.get(op)
        if not isinstance(operation, dict):
            continue
        merged = _merge_parameter_lists(path_parameters, operation.get("parameters"))
        if merged:
            copied = dict(operation)
            copied["parameters"] = merged
            out[op] = copied
    return out


def _paired_content_differs(
    left: dict,
    right: dict,
    *,
    root_base: object | None,
    root_cand: object | None,
    seen_refs: set[tuple[object, ...]],
    budget: _Budget,
    exact: bool,
) -> bool:
    shared, removed, added = pair_media_type_keys(left, right)
    if exact and (removed or added):
        return True
    for left_media, right_media in shared:
        if exact and media_type_key(left_media) != media_type_key(right_media):
            return True
        if media_type_parameters(left_media) != media_type_parameters(right_media):
            return True
        if exact:
            if _exact_residual_differ(
                left[left_media],
                right[right_media],
                root_base=root_base,
                root_cand=root_cand,
                seen=seen_refs,
                budget=budget,
            ):
                return True
        elif _shared_opaque_differs(
            left[left_media],
            right[right_media],
            root_base=root_base,
            root_cand=root_cand,
            seen_refs=seen_refs,
            budget=budget,
        ):
            return True
    return False


def _shared_opaque_differs(
    baseline: object,
    candidate: object,
    *,
    root_base: object | None = None,
    root_cand: object | None = None,
    as_map: bool = False,
    components_children: bool = False,
    exact_content: bool = False,
    seen_refs: set[tuple[object, ...]] | None = None,
    budget: _Budget | None = None,
) -> bool:
    """True when residual fields differ on elements present in both trees.

    ``as_map``: name-keyed map — only shared keys, additions ignored.
    ``components_children``: every child of ``components`` is also a map.
    ``exact_content``: compare ``content`` exactly (parameters/headers); body
    content stays shared-key.
    Covered leaves that oasdiff reports at that location are ignored; keywords
    measured as silent (``pattern``, ``multipleOf``, …) stay residual.
    """
    if seen_refs is None:
        seen_refs = set()
    if budget is None:
        budget = _Budget()
    budget.tick()

    if isinstance(baseline, dict) and isinstance(candidate, dict):
        left_ref, right_ref = baseline.get("$ref"), candidate.get("$ref")
        if not as_map and isinstance(left_ref, str) and left_ref == right_ref:
            # Same target (walked under components); siblings can still differ.
            if _canonical(_siblings(baseline)) != _canonical(_siblings(candidate)):
                return True
        elif not as_map and left_ref != right_ref:
            # Only ref→ref pairs identify both sides; inline→ref must always be
            # compared, because each inline copy can differ. Include OpenAPI 3.1
            # sibling keywords in the memo key so a rename that also changes a
            # silent sibling is not skipped after the first use of the pair.
            if isinstance(left_ref, str) and isinstance(right_ref, str):
                pair = (
                    "shared",
                    _ref_with_siblings_id(baseline),
                    _ref_with_siblings_id(candidate),
                )
                if pair in seen_refs:
                    return False
                seen_refs.add(pair)
            baseline = _deref(baseline, root_base)
            candidate = _deref(candidate, root_cand)

        if not as_map:
            left_ap = baseline.get("additionalProperties", True)
            right_ap = candidate.get("additionalProperties", True)
            if not (isinstance(left_ap, dict) and isinstance(right_ap, dict)):
                if left_ap != right_ap:
                    return True
            if len(baseline.get("allOf") or []) != len(candidate.get("allOf") or []):
                return True
            if ("items" in baseline) != ("items" in candidate):
                return True

        if as_map:
            for child in set(baseline) & set(candidate):
                if components_children and child == "examples":
                    continue
                left, right = baseline[child], candidate[child]
                child_as_map = (
                    components_children
                    and isinstance(left, dict)
                    and isinstance(right, dict)
                )
                if _shared_opaque_differs(
                    left,
                    right,
                    root_base=root_base,
                    root_cand=root_cand,
                    as_map=child_as_map,
                    exact_content=exact_content,
                    seen_refs=seen_refs,
                    budget=budget,
                ):
                    return True
            return False

        if "components" in baseline and "components" in candidate:
            left_c, right_c = baseline["components"], candidate["components"]
            if isinstance(left_c, dict) and isinstance(right_c, dict):
                if _shared_opaque_differs(
                    left_c,
                    right_c,
                    root_base=root_base,
                    root_cand=root_cand,
                    as_map=True,
                    components_children=True,
                    seen_refs=seen_refs,
                    budget=budget,
                ):
                    return True

        if "content" in baseline and "content" in candidate:
            left_ct, right_ct = baseline["content"], candidate["content"]
            use_exact = (
                exact_content
                or _looks_like_parameter(baseline)
                or _looks_like_parameter(candidate)
            )
            if isinstance(left_ct, dict) and isinstance(right_ct, dict):
                if _paired_content_differs(
                    left_ct,
                    right_ct,
                    root_base=root_base,
                    root_cand=root_cand,
                    seen_refs=seen_refs,
                    budget=budget,
                    exact=use_exact,
                ):
                    return True
            elif _exact_residual_differ(
                left_ct,
                right_ct,
                root_base=root_base,
                root_cand=root_cand,
                seen=seen_refs,
                budget=budget,
                as_map=True,
            ):
                return True

        for map_key in _MAP_CONTAINERS:
            if map_key == "content":
                continue
            if map_key not in baseline or map_key not in candidate:
                continue
            left_map, right_map = baseline[map_key], candidate[map_key]
            if not isinstance(left_map, dict) or not isinstance(right_map, dict):
                continue
            # Shared response headers: exact pairwise compare.
            if map_key == "headers":
                shared, _removed, _added = pair_map_keys(left_map, right_map, header_key)
                for left_name, right_name in shared:
                    if _exact_residual_differ(
                        left_map[left_name],
                        right_map[right_name],
                        root_base=root_base,
                        root_cand=root_cand,
                        seen=seen_refs,
                        budget=budget,
                    ):
                        return True
                continue
            if map_key == "paths":
                shared, _removed, _added = pair_map_keys(
                    left_map, right_map, path_template_key
                )
                for left_path, right_path in shared:
                    left_item = left_map[left_path]
                    right_item = right_map[right_path]
                    if _shared_opaque_differs(
                        _path_item_with_merged_parameters(
                            _align_path_parameters(left_item, left_path, root_base)
                        ),
                        _path_item_with_merged_parameters(
                            _align_path_parameters(right_item, right_path, root_cand)
                        ),
                        root_base=root_base,
                        root_cand=root_cand,
                        exact_content=exact_content,
                        seen_refs=seen_refs,
                        budget=budget,
                    ):
                        return True
                continue
            if _shared_opaque_differs(
                left_map,
                right_map,
                root_base=root_base,
                root_cand=root_cand,
                as_map=True,
                exact_content=exact_content,
                seen_refs=seen_refs,
                budget=budget,
            ):
                return True
            if map_key == "responses":
                # Silent when ``default`` or a range such as ``4XX`` is added/removed.
                for code in set(left_map) ^ set(right_map):
                    if code == "default" or str(code).upper().endswith("XX"):
                        return True
                if "default" in left_map and "default" in right_map:
                    if _shared_opaque_differs(
                        left_map["default"],
                        right_map["default"],
                        root_base=root_base,
                        root_cand=root_cand,
                        seen_refs=seen_refs,
                        budget=budget,
                    ):
                        return True

        for op in _PATH_OPERATIONS:
            if op not in baseline or op not in candidate:
                continue
            if _shared_opaque_differs(
                baseline[op],
                candidate[op],
                root_base=root_base,
                root_cand=root_cand,
                seen_refs=seen_refs,
                budget=budget,
            ):
                return True

        if "parameters" in baseline and "parameters" in candidate:
            left_map = _param_map(baseline["parameters"], root_base)
            right_map = _param_map(candidate["parameters"], root_cand)
            if left_map or right_map:
                for key in set(left_map) & set(right_map):
                    if _nested_limits_differ(
                        left_map[key].get("schema"),
                        right_map[key].get("schema"),
                        root_base=root_base,
                        root_cand=root_cand,
                        seen=seen_refs,
                        budget=budget,
                    ):
                        return True
                    if _shared_opaque_differs(
                        left_map[key],
                        right_map[key],
                        root_base=root_base,
                        root_cand=root_cand,
                        exact_content=True,
                        seen_refs=seen_refs,
                        budget=budget,
                    ):
                        return True
            elif _shared_opaque_differs(
                baseline["parameters"],
                candidate["parameters"],
                root_base=root_base,
                root_cand=root_cand,
                seen_refs=seen_refs,
                budget=budget,
            ):
                return True

        for key in sorted(set(baseline) & set(candidate)):
            if key in _TEXT_ONLY_KEYS or key in _MAP_CONTAINERS or key in _PATH_OPERATIONS:
                continue
            if key in {"parameters", "components", "content", "security"}:
                continue
            if isinstance(key, str) and key.startswith("x-"):
                continue
            if key in _OASDIFF_CHECKED_KEYS:
                left, right = baseline[key], candidate[key]
                if isinstance(left, dict) and isinstance(right, dict):
                    if _shared_opaque_differs(
                        left,
                        right,
                        root_base=root_base,
                        root_cand=root_cand,
                        exact_content=exact_content,
                        seen_refs=seen_refs,
                        budget=budget,
                    ):
                        return True
                elif isinstance(left, list) and isinstance(right, list):
                    for left_item, right_item in _pair_members(left, right, budget):
                        if isinstance(left_item, dict) and isinstance(right_item, dict):
                            if _shared_opaque_differs(
                                left_item,
                                right_item,
                                root_base=root_base,
                                root_cand=root_cand,
                                seen_refs=seen_refs,
                                budget=budget,
                            ):
                                return True
                continue
            if _exact_residual_differ(
                baseline[key],
                candidate[key],
                root_base=root_base,
                root_cand=root_cand,
                seen=seen_refs,
                budget=budget,
                as_map=key in _EXACT_NAME_MAPS,
                link_object=key == "links",
            ):
                return True

        for key in set(baseline) | set(candidate):
            if key in _TEXT_ONLY_KEYS or key in _MAP_CONTAINERS or key in _PATH_OPERATIONS:
                continue
            if key in {"parameters", "components", "content", "security"}:
                continue
            if key in _OASDIFF_CHECKED_KEYS:
                continue
            if isinstance(key, str) and key.startswith("x-"):
                continue
            if (key in baseline) != (key in candidate):
                return True
        # schema ↔ content switches only on parameters / headers.
        if exact_content or _looks_like_parameter(baseline) or _looks_like_parameter(
            candidate
        ):
            for key in ("schema", "content"):
                if (key in baseline) != (key in candidate):
                    return True
        return False

    if isinstance(baseline, list) and isinstance(candidate, list):
        if _is_param_list(baseline) or _is_param_list(candidate):
            left_map = _param_map(baseline, root_base)
            right_map = _param_map(candidate, root_cand)
            for key in set(left_map) & set(right_map):
                if _nested_limits_differ(
                    left_map[key].get("schema"),
                    right_map[key].get("schema"),
                    root_base=root_base,
                    root_cand=root_cand,
                    seen=seen_refs,
                    budget=budget,
                ):
                    return True
                if _shared_opaque_differs(
                    left_map[key],
                    right_map[key],
                    root_base=root_base,
                    root_cand=root_cand,
                    exact_content=True,
                    seen_refs=seen_refs,
                    budget=budget,
                ):
                    return True
            return False
        for index in range(min(len(baseline), len(candidate))):
            if isinstance(baseline[index], dict) and isinstance(candidate[index], dict):
                if _shared_opaque_differs(
                    baseline[index],
                    candidate[index],
                    root_base=root_base,
                    root_cand=root_cand,
                    seen_refs=seen_refs,
                    budget=budget,
                ):
                    return True
        return False

    return False


def opaque_surface_digest(raw: bytes) -> str | None:
    """Digest of one document's residual projection (evidence drift checks)."""
    try:
        doc = load_document(raw)
    except (UnicodeDecodeError, ValueError):
        return None
    return sha256_bytes(_canonical(_residual_projection(doc)).encode("utf-8"))


def opaque_surfaces_differ(baseline_raw: bytes, candidate_raw: bytes) -> bool | None:
    """True when shared-element residual fields differ (oasdiff-blind deltas).

    Only elements present in both documents are compared. Parameters match by
    ``(in, name)`` (resolving local ``#/components/parameters/...`` refs),
    path parameters by template position, and header parameters without case;
    paths match by template, headers by case-insensitive name, and media types
    first by exact name, then by identity without parameters. Text-only
    fields and oasdiff-covered leaves *at locations where oasdiff reports
    them* are ignored. New endpoints or newly added properties do not create
    a mismatch.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return None
    try:
        return _shared_opaque_differs(
            baseline,
            candidate,
            root_base=baseline,
            root_cand=candidate,
            seen_refs=set(),
            budget=_Budget(),
        )
    except (RecursionError, _OpaqueLimit):
        return None
    except AmbiguousPairing:
        return True

