"""Detect keyword×location deltas between two OpenAPI documents.

Used to fail closed when a changed pair is unreported or absent from the
generated coverage matrix. Parse failures count as a miss.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

from infrastructure.contract_change.coverage import coverage_status
from infrastructure.contract_change.opaque import json_values_differ, load_document
from infrastructure.contract_change.pairing import (
    AmbiguousPairing,
    header_key,
    pair_map_keys,
    pair_media_type_keys,
    parameter_identity,
    path_parameter_slots,
    path_template_key,
)

_VISIT_LIMIT = 1_000_000
_TIME_LIMIT_SECONDS = 2.0
_SchemaRefVisit = tuple[str, str, str, str, bool]


class _WalkLimit(Exception):
    """Raised when the coverage walk exceeds its work or time budget."""


class _Budget:
    def __init__(self) -> None:
        self.visits = 0
        self.deadline = time.monotonic() + _TIME_LIMIT_SECONDS

    def tick(self) -> None:
        self.visits += 1
        if self.visits > _VISIT_LIMIT or time.monotonic() > self.deadline:
            raise _WalkLimit


_OPS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)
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
_NAME_MAPS = frozenset(
    {
        "properties",
        "patternProperties",
        "dependentSchemas",
        "dependentRequired",
        "$defs",
        "definitions",
        "callbacks",
        "headers",
        "content",
        "encoding",
        "links",
        "responses",
        "requestBodies",
        "schemas",
        "securitySchemes",
        "paths",
        "webhooks",
        "mapping",
        "variables",
        "parameters",
    }
)
_TEXT_STRIPPED_SCHEMA_MAPS = frozenset(
    {"$defs", "definitions", "patternProperties", "dependentSchemas"}
)
_LITERAL_VALUE_KEYS = frozenset({"const", "enum", "default"})
_LINK_LITERAL_KEYS = frozenset({"requestBody", "parameters"})
_SCHEMA_WALK_KEYS = (
    "properties",
    "items",
    "additionalProperties",
    "unevaluatedProperties",
    "unevaluatedItems",
    "contains",
    "not",
    "propertyNames",
    "if",
    "then",
    "else",
    "allOf",
    "oneOf",
    "anyOf",
    "prefixItems",
)
_PARAM_IN_TO_LOCATION = {
    "query": "query_parameter_schema",
    "header": "header_parameter_schema",
    "path": "path_parameter_schema",
    "cookie": "cookie_parameter_schema",
}
_PARAMETER_SCHEMA_LOCATIONS = frozenset(_PARAM_IN_TO_LOCATION.values())
_PARAMETER_COMBINATOR_LOCATION = {
    "query_parameter_schema": "query_parameter_combinator_schema",
    "header_parameter_schema": "header_parameter_combinator_schema",
    "path_parameter_schema": "path_parameter_combinator_schema",
    "cookie_parameter_schema": "cookie_parameter_combinator_schema",
}
_PARAMETER_COMBINATOR_LOCATIONS = frozenset(_PARAMETER_COMBINATOR_LOCATION.values())
_COMBINATOR_REF_KEYWORD = "combinator.$ref"
_COMBINATOR_REF_LOCATIONS = _PARAMETER_SCHEMA_LOCATIONS | _PARAMETER_COMBINATOR_LOCATIONS


def coverage_miss_for_specs(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """True when a changed pair is not covered, or the documents cannot be parsed.

    Unreported pairs are known engine misses and fail closed here so a silent
    change cannot map to ``non_breaking``.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return True
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return True
    try:
        for location, keyword in _changed_pairs(baseline, candidate):
            if coverage_status(keyword, location) != "covered":
                return True
    except (_WalkLimit, RecursionError, AmbiguousPairing):
        return True
    return False


def _changed_pairs(baseline: dict, candidate: dict) -> Iterator[tuple[str, str]]:
    seen: set[_SchemaRefVisit] = set()
    budget = _Budget()
    left_paths = baseline.get("paths") if isinstance(baseline.get("paths"), dict) else {}
    right_paths = (
        candidate.get("paths") if isinstance(candidate.get("paths"), dict) else {}
    )
    shared_paths, removed_paths, added_paths = pair_map_keys(
        left_paths, right_paths, path_template_key
    )
    if removed_paths:
        yield ("path", "removed")
    if added_paths:
        yield ("path", "added")
    if _servers_canonical(baseline.get("servers")) != _servers_canonical(
        candidate.get("servers")
    ):
        yield ("servers", "url")
    if _canonical(baseline.get("security")) != _canonical(candidate.get("security")):
        yield ("security", "removed")
    if _canonical(baseline.get("webhooks")) != _canonical(candidate.get("webhooks")):
        yield ("webhooks", "changed")
    for left_path, right_path in shared_paths:
        left_item = _resolve_ref(left_paths[left_path], baseline)
        right_item = _resolve_ref(right_paths[right_path], candidate)
        if not isinstance(left_item, dict) or not isinstance(right_item, dict):
            continue
        yield from _path_item_pairs(
            left_item,
            right_item,
            baseline,
            candidate,
            seen=seen,
            budget=budget,
            left_path=left_path,
            right_path=right_path,
        )
    left_webhooks = (
        baseline.get("webhooks") if isinstance(baseline.get("webhooks"), dict) else {}
    )
    right_webhooks = (
        candidate.get("webhooks") if isinstance(candidate.get("webhooks"), dict) else {}
    )
    for name in left_webhooks.keys() & right_webhooks.keys():
        left_item = _resolve_ref(left_webhooks[name], baseline)
        right_item = _resolve_ref(right_webhooks[name], candidate)
        if not isinstance(left_item, dict) or not isinstance(right_item, dict):
            continue
        yield from _path_item_pairs(
            left_item,
            right_item,
            baseline,
            candidate,
            seen=seen,
            budget=budget,
            left_path=f"webhook:{name}",
            right_path=f"webhook:{name}",
        )
    if _discriminator_coverage_miss(baseline, candidate, seen, budget):
        yield ("discriminator", "subtype")
    if not _document_has_operations(baseline) and _components_changed(
        baseline, candidate
    ):
        yield ("components", "schema")


_SKIP_COMPONENT_SECTIONS = frozenset({"examples", "securitySchemes"})
_RESPONSE_SCHEMA_LOCATIONS = frozenset(
    {"response_body_schema", "response_property", "response_header_schema"}
)


def _document_has_operations(document: dict) -> bool:
    paths = document.get("paths")
    if isinstance(paths, dict) and paths:
        return True
    webhooks = document.get("webhooks")
    return isinstance(webhooks, dict) and bool(webhooks)


def _components(document: dict) -> dict:
    components = document.get("components")
    return components if isinstance(components, dict) else {}


def _component_schemas(document: dict) -> dict:
    schemas = _components(document).get("schemas")
    return schemas if isinstance(schemas, dict) else {}


def _schema_component_name(ref: object) -> str | None:
    if not isinstance(ref, str) or not ref.startswith("#/components/schemas/"):
        return None
    name = ref.rsplit("/", 1)[-1]
    return name.replace("~1", "/").replace("~0", "~")


def _mapping_schema_name(target: object) -> str | None:
    named = _schema_component_name(target)
    if named:
        return named
    if (
        isinstance(target, str)
        and target
        and "/" not in target
        and not target.startswith("#")
    ):
        return target
    return None


def _schema_structure(value: object) -> str:
    return _canonical(_without_text_and_extensions(value))


def _components_changed(baseline: dict, candidate: dict) -> bool:
    left = _components(baseline)
    right = _components(candidate)
    for section in set(left) | set(right):
        if section in _SKIP_COMPONENT_SECTIONS:
            continue
        left_section = left.get(section)
        right_section = right.get(section)
        if isinstance(left_section, dict) and isinstance(right_section, dict):
            for name in set(left_section) | set(right_section):
                if name not in right_section:
                    return True
                if name not in left_section:
                    continue
                if _schema_structure(left_section[name]) != _schema_structure(
                    right_section[name]
                ):
                    return True
            continue
        if _schema_structure(left_section) != _schema_structure(right_section):
            return True
    return False


def _visit_side(location: str) -> str:
    if location in _RESPONSE_SCHEMA_LOCATIONS or location.startswith("response"):
        return "response"
    return "request"


def _reached_schema_names(seen: set[_SchemaRefVisit]) -> dict[str, set[str]]:
    reached = {"request": set(), "response": set()}
    for location, _property, left_ref, right_ref, _flag in seen:
        side = _visit_side(location)
        for ref in (left_ref, right_ref):
            name = _schema_component_name(ref)
            if name:
                reached[side].add(name)
    return reached


def _discriminator_coverage_miss(
    baseline: dict,
    candidate: dict,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
) -> bool:
    if not (
        _document_has_discriminator(baseline, budget)
        or _document_has_discriminator(candidate, budget)
    ):
        return False
    left_graph = _discriminator_graph(baseline, budget)
    right_graph = _discriminator_graph(candidate, budget)
    related = left_graph.related | right_graph.related
    if not related:
        return False
    left = _component_schemas(baseline)
    right = _component_schemas(candidate)
    reached = _reached_schema_names(seen)
    implied = {
        "request": _expand_discriminator_side(
            baseline, "request", reached["request"], left_graph, budget
        )
        | _expand_discriminator_side(
            candidate, "request", reached["request"], right_graph, budget
        ),
        "response": _expand_discriminator_side(
            baseline, "response", reached["response"], left_graph, budget
        )
        | _expand_discriminator_side(
            candidate, "response", reached["response"], right_graph, budget
        ),
    }
    watched = related | left_graph.dependents | right_graph.dependents
    for name in watched:
        budget.tick()
        if name not in left:
            continue
        removed = name not in right
        changed = (not removed) and _schema_structure(left[name]) != _schema_structure(
            right[name]
        )
        if not removed and not changed:
            continue
        if any(
            name in implied[side] and name not in reached[side]
            for side in ("request", "response")
        ):
            return True
    return False


class _DiscriminatorGraph:
    def __init__(
        self,
        edges: dict[str, set[str]],
        related: set[str],
        dependents: set[str],
        mapping_seeds: dict[str, set[str]],
        ref_seeds: dict[str, set[str]],
    ) -> None:
        self.edges = edges
        self.related = related
        self.dependents = dependents
        self.mapping_seeds = mapping_seeds
        self.ref_seeds = ref_seeds


def _discriminator_graph(document: dict, budget: _Budget) -> _DiscriminatorGraph:
    schemas = _component_schemas(document)
    parents, mappings = _scan_discriminators(document, budget)
    children: dict[str, set[str]] = {}
    for name, schema in schemas.items():
        budget.tick()
        for parent in _allof_parent_names(schema, document):
            children.setdefault(parent, set()).add(str(name))
    related: set[str] = set()
    for mapping in mappings:
        for target in mapping.values():
            mapped = _mapping_schema_name(target)
            if mapped:
                related.add(mapped)
    pending = list(parents)
    seen_related = set(parents)
    while pending:
        current = pending.pop()
        for child in children.get(current, ()):
            related.add(child)
            if child not in seen_related:
                seen_related.add(child)
                pending.append(child)
    edges: dict[str, set[str]] = {str(name): set() for name in schemas}
    dependents: set[str] = set()
    for name, schema in schemas.items():
        budget.tick()
        key = str(name)
        refs = {
            ref_name
            for ref_name in _schema_ref_names(schema, budget)
            if ref_name in schemas
        }
        edges[key].update(refs)
        if key in parents or key in related:
            resolved = _resolve_ref(schema, document)
            for mapping in _schema_tree_mappings(resolved, budget):
                for target in mapping.values():
                    mapped = _mapping_schema_name(target)
                    if mapped:
                        edges[key].add(mapped)
            edges[key].update(children.get(key, ()))
    pending_deps = list(related)
    seen_deps = set(related)
    while pending_deps:
        current = pending_deps.pop()
        for ref_name in _schema_ref_names(schemas.get(current), budget):
            if ref_name in schemas and ref_name not in seen_deps:
                seen_deps.add(ref_name)
                pending_deps.append(ref_name)
                dependents.add(ref_name)
    dependents -= related | parents
    mapping_seeds, ref_seeds = _sided_operation_seeds(document, budget)
    return _DiscriminatorGraph(edges, related, dependents, mapping_seeds, ref_seeds)


def _expand_discriminator_side(
    document: dict,
    side: str,
    reached: set[str],
    graph: _DiscriminatorGraph,
    budget: _Budget,
) -> set[str]:
    schemas = _component_schemas(document)
    pending = [
        name
        for name in (reached | graph.mapping_seeds[side] | graph.ref_seeds[side])
        if name in schemas
    ]
    implied: set[str] = set()
    while pending:
        budget.tick()
        current = pending.pop()
        if current in implied:
            continue
        implied.add(current)
        for nxt in graph.edges.get(current, ()):
            if nxt not in implied:
                pending.append(nxt)
    return implied


def _sided_operation_seeds(
    document: dict, budget: _Budget
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    mapping_seeds = {"request": set(), "response": set()}
    ref_seeds = {"request": set(), "response": set()}
    paths = document.get("paths") if isinstance(document.get("paths"), dict) else {}
    webhooks = (
        document.get("webhooks") if isinstance(document.get("webhooks"), dict) else {}
    )
    schemas = _component_schemas(document)
    walked = {"request": set(), "response": set()}
    for collection in (paths, webhooks):
        for item in collection.values():
            budget.tick()
            resolved = _resolve_ref(item, document)
            if not isinstance(resolved, dict):
                continue
            for side, schema in _path_item_sided_schemas(resolved, document):
                mapped, refs = _deep_schema_seeds(
                    schema, schemas, walked[side], budget
                )
                mapping_seeds[side].update(mapped)
                ref_seeds[side].update(refs)
    return mapping_seeds, ref_seeds


def _deep_schema_seeds(
    node: object,
    schemas: dict,
    walked: set[str],
    budget: _Budget,
) -> tuple[set[str], set[str]]:
    mapped: set[str] = set()
    refs: set[str] = set()
    pending = [node]
    seen_nodes: set[int] = set()
    while pending:
        budget.tick()
        current = pending.pop()
        marker = id(current)
        if marker in seen_nodes:
            continue
        seen_nodes.add(marker)
        if isinstance(current, dict):
            ref_name = _schema_component_name(current.get("$ref"))
            if ref_name:
                refs.add(ref_name)
                if ref_name not in walked:
                    walked.add(ref_name)
                    pending.append(schemas.get(ref_name))
            discriminator = current.get("discriminator")
            if isinstance(discriminator, dict):
                mapping = discriminator.get("mapping")
                if isinstance(mapping, dict):
                    for target in mapping.values():
                        name = _mapping_schema_name(target)
                        if name:
                            mapped.add(name)
            pending.extend(value for key, value in current.items() if key != "$ref")
        elif isinstance(current, list):
            pending.extend(current)
    return mapped, refs


def _document_has_discriminator(node: object, budget: _Budget) -> bool:
    stack = [node]
    seen_nodes: set[int] = set()
    while stack:
        budget.tick()
        current = stack.pop()
        marker = id(current)
        if marker in seen_nodes:
            continue
        seen_nodes.add(marker)
        if isinstance(current, dict):
            if isinstance(current.get("discriminator"), dict):
                return True
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return False


def _scan_discriminators(
    document: dict, budget: _Budget
) -> tuple[set[str], list[dict]]:
    parents: set[str] = set()
    mappings: list[dict] = []
    for name, schema in _component_schemas(document).items():
        budget.tick()
        nodes = _schema_tree_discriminator_nodes(
            _resolve_ref(schema, document), budget
        )
        if nodes:
            parents.add(str(name))
        for discriminator in nodes:
            mapping = discriminator.get("mapping")
            if isinstance(mapping, dict):
                mappings.append(mapping)
    for item in _operation_schema_roots(document, budget):
        for discriminator in _schema_tree_discriminator_nodes(item, budget):
            mapping = discriminator.get("mapping")
            if isinstance(mapping, dict):
                mappings.append(mapping)
    return parents, mappings


def _schema_tree_mappings(node: object, budget: _Budget) -> list[dict]:
    mappings: list[dict] = []
    for discriminator in _schema_tree_discriminator_nodes(node, budget):
        mapping = discriminator.get("mapping")
        if isinstance(mapping, dict):
            mappings.append(mapping)
    return mappings


def _schema_tree_discriminator_nodes(node: object, budget: _Budget) -> list[dict]:
    found: list[dict] = []
    stack = [node]
    while stack:
        budget.tick()
        current = stack.pop()
        if isinstance(current, dict):
            discriminator = current.get("discriminator")
            if isinstance(discriminator, dict):
                found.append(discriminator)
            stack.extend(value for key, value in current.items() if key != "$ref")
        elif isinstance(current, list):
            stack.extend(current)
    return found


def _allof_parent_names(schema: object, document: dict) -> set[str]:
    resolved = _resolve_ref(schema, document)
    if not isinstance(resolved, dict):
        return set()
    names: set[str] = set()
    members = resolved.get("allOf")
    if not isinstance(members, list):
        return names
    for member in members:
        if not isinstance(member, dict):
            continue
        parent = _schema_component_name(member.get("$ref"))
        if parent:
            names.add(parent)
    return names


def _schema_ref_names(node: object, budget: _Budget) -> set[str]:
    names: set[str] = set()
    stack = [node]
    while stack:
        budget.tick()
        current = stack.pop()
        if isinstance(current, dict):
            mapped = _schema_component_name(current.get("$ref"))
            if mapped:
                names.add(mapped)
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return names


def _operation_schema_roots(document: dict, budget: _Budget) -> list[object]:
    roots: list[object] = []
    for collection_name in ("paths", "webhooks"):
        collection = document.get(collection_name)
        if not isinstance(collection, dict):
            continue
        for item in collection.values():
            budget.tick()
            resolved = _resolve_ref(item, document)
            if not isinstance(resolved, dict):
                continue
            roots.extend(_path_item_schema_roots(resolved, document))
    return roots


def _path_item_schema_roots(item: dict, document: dict) -> list[object]:
    roots: list[object] = []
    parameters = item.get("parameters")
    if isinstance(parameters, list):
        for parameter in parameters:
            resolved = _resolve_ref(parameter, document)
            if isinstance(resolved, dict):
                roots.append(resolved.get("schema"))
    for method in _OPS:
        operation = item.get(method)
        if not isinstance(operation, dict):
            continue
        op_parameters = operation.get("parameters")
        if isinstance(op_parameters, list):
            for parameter in op_parameters:
                resolved = _resolve_ref(parameter, document)
                if isinstance(resolved, dict):
                    roots.append(resolved.get("schema"))
        body = _resolve_ref(operation.get("requestBody"), document)
        if isinstance(body, dict) and isinstance(body.get("content"), dict):
            for media in body["content"].values():
                if isinstance(media, dict):
                    roots.append(media.get("schema"))
        responses = operation.get("responses")
        if isinstance(responses, dict):
            for response in responses.values():
                resolved = _resolve_ref(response, document)
                if not isinstance(resolved, dict):
                    continue
                content = resolved.get("content")
                if isinstance(content, dict):
                    for media in content.values():
                        if isinstance(media, dict):
                            roots.append(media.get("schema"))
    return roots


def _path_item_sided_schemas(item: dict, document: dict) -> list[tuple[str, object]]:
    sided: list[tuple[str, object]] = []
    parameters = item.get("parameters")
    if isinstance(parameters, list):
        for parameter in parameters:
            resolved = _resolve_ref(parameter, document)
            if isinstance(resolved, dict):
                sided.append(("request", resolved.get("schema")))
    for method in _OPS:
        operation = item.get(method)
        if not isinstance(operation, dict):
            continue
        op_parameters = operation.get("parameters")
        if isinstance(op_parameters, list):
            for parameter in op_parameters:
                resolved = _resolve_ref(parameter, document)
                if isinstance(resolved, dict):
                    sided.append(("request", resolved.get("schema")))
        body = _resolve_ref(operation.get("requestBody"), document)
        if isinstance(body, dict) and isinstance(body.get("content"), dict):
            for media in body["content"].values():
                if isinstance(media, dict):
                    sided.append(("request", media.get("schema")))
        responses = operation.get("responses")
        if isinstance(responses, dict):
            for response in responses.values():
                resolved = _resolve_ref(response, document)
                if not isinstance(resolved, dict):
                    continue
                content = resolved.get("content")
                if isinstance(content, dict):
                    for media in content.values():
                        if isinstance(media, dict):
                            sided.append(("response", media.get("schema")))
                headers = resolved.get("headers")
                if isinstance(headers, dict):
                    for header in headers.values():
                        resolved_header = _resolve_ref(header, document)
                        if isinstance(resolved_header, dict):
                            sided.append(("response", resolved_header.get("schema")))
    return sided


def _path_item_pairs(
    left: dict,
    right: dict,
    root_base: dict,
    root_cand: dict,
    *,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
    left_path: str = "",
    right_path: str = "",
) -> Iterator[tuple[str, str]]:
    shared_ops = [op for op in _OPS if op in left and op in right]
    if not shared_ops:
        yield from _parameter_list_pairs(
            left.get("parameters"),
            right.get("parameters"),
            root_base,
            root_cand,
            seen=seen,
            budget=budget,
            left_path=left_path,
            right_path=right_path,
        )
    for op in shared_ops:
        left_op, right_op = left[op], right[op]
        if not isinstance(left_op, dict) or not isinstance(right_op, dict):
            continue
        yield from _operation_pairs(
            left_op,
            right_op,
            root_base,
            root_cand,
            seen=seen,
            budget=budget,
            left_path_parameters=left.get("parameters"),
            right_path_parameters=right.get("parameters"),
            left_path=left_path,
            right_path=right_path,
        )


def _operation_pairs(
    left: dict,
    right: dict,
    root_base: dict,
    root_cand: dict,
    *,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
    left_path_parameters: object = None,
    right_path_parameters: object = None,
    left_path: str = "",
    right_path: str = "",
) -> Iterator[tuple[str, str]]:
    if _canonical(left.get("security")) != _canonical(right.get("security")):
        yield ("security", "removed")
    yield from _parameter_list_pairs(
        _merged_parameters(left_path_parameters, left.get("parameters")),
        _merged_parameters(right_path_parameters, right.get("parameters")),
        root_base,
        root_cand,
        seen=seen,
        budget=budget,
        left_path=left_path,
        right_path=right_path,
    )
    left_body = _resolve_ref(left.get("requestBody"), root_base)
    right_body = _resolve_ref(right.get("requestBody"), root_cand)
    if isinstance(left_body, dict) and isinstance(right_body, dict):
        if left_body.get("required") != right_body.get("required"):
            yield ("request_body", "required")
        yield from _content_schema_pairs(
            left_body.get("content"),
            right_body.get("content"),
            root_location="body_root_schema",
            property_location="request_property",
            root_base=root_base,
            root_cand=root_cand,
            seen=seen,
            budget=budget,
        )
    if _structural_canonical(
        left.get("callbacks"), names=True
    ) != _structural_canonical(right.get("callbacks"), names=True):
        yield ("callbacks", "changed")
    left_res = left.get("responses") if isinstance(left.get("responses"), dict) else {}
    right_res = right.get("responses") if isinstance(right.get("responses"), dict) else {}
    if set(left_res) - set(right_res):
        yield ("response_status", "removed")
    for code in set(left_res) & set(right_res):
        left_r = _resolve_ref(left_res[code], root_base)
        right_r = _resolve_ref(right_res[code], root_cand)
        if not isinstance(left_r, dict) or not isinstance(right_r, dict):
            continue
        yield from _content_schema_pairs(
            left_r.get("content"),
            right_r.get("content"),
            root_location="response_body_schema",
            property_location="response_property",
            root_base=root_base,
            root_cand=root_cand,
            seen=seen,
            budget=budget,
        )
        yield from _header_pairs(
            left_r.get("headers"),
            right_r.get("headers"),
            root_base,
            root_cand,
            seen=seen,
            budget=budget,
        )


def _parameter_list_pairs(
    left: object,
    right: object,
    root_base: dict,
    root_cand: dict,
    *,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
    left_path: str = "",
    right_path: str = "",
) -> Iterator[tuple[str, str]]:
    left_map = _param_map(left, root_base, left_path)
    right_map = _param_map(right, root_cand, right_path)
    if set(left_map) - set(right_map):
        yield ("parameter", "removed")
    for key in set(left_map) & set(right_map):
        left_p, right_p = left_map[key], right_map[key]
        location = _PARAM_IN_TO_LOCATION.get(key[0], "query_parameter_schema")
        if left_p.get("explode") != right_p.get("explode"):
            yield ("query_parameter", "explode")
        if left_p.get("style") != right_p.get("style"):
            yield ("query_parameter", "style")
        yield from _schema_pairs(
            left_p.get("schema"),
            right_p.get("schema"),
            location,
            root_base,
            root_cand,
            seen=seen,
            budget=budget,
        )


def _header_pairs(
    left: object,
    right: object,
    root_base: dict,
    root_cand: dict,
    *,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
) -> Iterator[tuple[str, str]]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return
    shared, _removed, _added = pair_map_keys(left, right, header_key)
    for left_name, right_name in shared:
        left_h = _resolve_ref(left[left_name], root_base)
        right_h = _resolve_ref(right[right_name], root_cand)
        if isinstance(left_h, dict) and isinstance(right_h, dict):
            yield from _schema_pairs(
                left_h.get("schema"),
                right_h.get("schema"),
                "response_header_schema",
                root_base,
                root_cand,
                seen=seen,
                budget=budget,
            )


def _content_schema_pairs(
    left: object,
    right: object,
    *,
    root_location: str,
    property_location: str,
    root_base: dict,
    root_cand: dict,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
) -> Iterator[tuple[str, str]]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return
    shared, _removed, _added = pair_media_type_keys(left, right)
    for left_media, right_media in shared:
        left_m, right_m = left[left_media], right[right_media]
        if not isinstance(left_m, dict) or not isinstance(right_m, dict):
            continue
        yield from _schema_pairs(
            left_m.get("schema"),
            right_m.get("schema"),
            root_location,
            root_base,
            root_cand,
            seen=seen,
            budget=budget,
            property_location=property_location,
        )


def _resolve_ref(node: object, root: dict) -> object:
    seen: set[str] = set()
    while isinstance(node, dict) and isinstance(node.get("$ref"), str):
        ref = node["$ref"]
        if not ref.startswith("#/") or ref in seen:
            break
        seen.add(ref)
        cursor: object = root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(cursor, dict) or part not in cursor:
                return node
            cursor = cursor[part]
        if not isinstance(cursor, dict):
            return node
        siblings = {key: value for key, value in node.items() if key != "$ref"}
        node = {**cursor, **siblings}
    return node


def _schema_pairs(
    left: object,
    right: object,
    location: str,
    root_base: dict,
    root_cand: dict,
    *,
    seen: set[_SchemaRefVisit],
    budget: _Budget,
    property_location: str | None = None,
    left_allof_parent: object = None,
    right_allof_parent: object = None,
) -> Iterator[tuple[str, str]]:
    budget.tick()
    if isinstance(left, dict) and isinstance(right, dict):
        left_ref, right_ref = left.get("$ref"), right.get("$ref")
        if left_ref != right_ref and (left_ref is not None or right_ref is not None):
            if not (
                location in _PARAMETER_COMBINATOR_LOCATIONS
                and _structural_canonical(_fully_expand(left, root_base, budget))
                == _structural_canonical(_fully_expand(right, root_cand, budget))
            ):
                yield (location, "$ref")
        if isinstance(left_ref, str) and isinstance(right_ref, str):
            pair = (
                location,
                property_location or "",
                left_ref,
                right_ref,
                _shared_ref_required_undeclared(
                    left,
                    right,
                    root_base,
                    root_cand,
                    budget,
                    left_allof_parent,
                    right_allof_parent,
                ),
            )
            if pair in seen:
                return
            seen.add(pair)
    left = _resolve_ref(left, root_base)
    right = _resolve_ref(right, root_cand)
    if not isinstance(left, dict) or not isinstance(right, dict):
        if _canonical(left) != _canonical(right):
            yield (location, "schema")
        return
    keys = {
        key
        for key in set(left) | set(right)
        if key not in _TEXT_ONLY_KEYS
        and key != "$ref"
        and not str(key).startswith("x-")
    }
    for keyword in keys:
        if keyword in _SCHEMA_WALK_KEYS:
            continue
        if _keyword_values_differ(str(keyword), left.get(keyword), right.get(keyword)):
            if str(keyword) == "required" and _required_change_undeclared(
                left,
                right,
                root_base,
                root_cand,
                budget,
                left_allof_parent,
                right_allof_parent,
            ):
                yield (location, "required-undeclared")
            else:
                yield (location, str(keyword))
    left_items, right_items = left.get("items"), right.get("items")
    if isinstance(left_items, dict) or isinstance(right_items, dict):
        if isinstance(left_items, dict) and isinstance(right_items, dict):
            if left_items.get("type") != right_items.get("type"):
                yield (location, "items.type")
            yield from _schema_pairs(
                left_items,
                right_items,
                location,
                root_base,
                root_cand,
                seen=seen,
                budget=budget,
                property_location=property_location,
            )
        elif left_items != right_items:
            yield (location, "items")
    for nest in (
        "additionalProperties",
        "unevaluatedProperties",
        "unevaluatedItems",
        "contains",
        "not",
        "propertyNames",
        "if",
        "then",
        "else",
    ):
        if nest in left or nest in right:
            if isinstance(left.get(nest), dict) and isinstance(right.get(nest), dict):
                yield from _schema_pairs(
                    left.get(nest),
                    right.get(nest),
                    location,
                    root_base,
                    root_cand,
                    seen=seen,
                    budget=budget,
                    property_location=property_location,
                )
            elif left.get(nest) != right.get(nest):
                yield (location, nest)
    for combinator in ("allOf", "oneOf", "anyOf", "prefixItems"):
        left_list, right_list = left.get(combinator), right.get(combinator)
        if isinstance(left_list, list) and isinstance(right_list, list):
            if len(left_list) != len(right_list):
                yield (location, combinator)
            member_location = _PARAMETER_COMBINATOR_LOCATION.get(location, location)
            member_property_location = (
                member_location
                if location in _PARAMETER_SCHEMA_LOCATIONS
                else property_location
            )
            for left_item, right_item in _pair_combinator_members(
                left_list, right_list, budget
            ):
                if (
                    location in _COMBINATOR_REF_LOCATIONS
                    and _combinator_ref_content_changed(
                        left_item,
                        right_item,
                        root_base,
                        root_cand,
                        budget,
                    )
                ):
                    yield (location, _COMBINATOR_REF_KEYWORD)
                yield from _schema_pairs(
                    left_item,
                    right_item,
                    member_location,
                    root_base,
                    root_cand,
                    seen=seen,
                    budget=budget,
                    property_location=member_property_location,
                    left_allof_parent=left if combinator == "allOf" else None,
                    right_allof_parent=right if combinator == "allOf" else None,
                )
        elif left_list != right_list:
            yield (location, combinator)
    left_props = left.get("properties")
    right_props = right.get("properties")
    nested_location = property_location or location
    if isinstance(left_props, dict) and isinstance(right_props, dict):
        if set(left_props) != set(right_props):
            yield (nested_location, "properties")
        for name in set(left_props) & set(right_props):
            yield from _schema_pairs(
                left_props[name],
                right_props[name],
                nested_location,
                root_base,
                root_cand,
                seen=seen,
                budget=budget,
                property_location=nested_location,
            )
    elif left_props != right_props:
        yield (nested_location, "properties")


def _param_map(
    params: object, root: dict, path: str = ""
) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if not isinstance(params, list):
        return out
    slots = path_parameter_slots(path)
    for item in params:
        resolved = _resolve_ref(item, root)
        if not isinstance(resolved, dict):
            continue
        name, location = resolved.get("name"), resolved.get("in")
        if isinstance(name, str) and isinstance(location, str):
            out[parameter_identity(location, name, path_slots=slots)] = resolved
    return out


def _merged_parameters(path_parameters: object, operation_parameters: object) -> list:
    """Merge path and operation parameters; the operation wins on a clash."""
    merged: list = []
    if isinstance(path_parameters, list):
        merged.extend(path_parameters)
    if isinstance(operation_parameters, list):
        merged.extend(operation_parameters)
    return merged


def _pair_combinator_members(
    left: list, right: list, budget: _Budget | None = None
) -> list[tuple[object, object]]:
    """Pair combinator members: equal ones first, then leftovers by position."""
    used = [False] * len(right)
    index: dict[str, list[int]] = {}
    for position, member in enumerate(right):
        if budget is not None:
            budget.tick()
        index.setdefault(_canonical(member), []).append(position)
    equal: list[tuple[object, object]] = []
    rest_left: list[object] = []
    for member in left:
        if budget is not None:
            budget.tick()
        slots = index.get(_canonical(member))
        if slots:
            match = slots.pop(0)
            used[match] = True
            equal.append((member, right[match]))
        else:
            rest_left.append(member)
    rest_right = [right[position] for position, taken in enumerate(used) if not taken]
    return equal + list(zip(rest_left, rest_right))


def _combinator_ref_content_changed(
    left: object,
    right: object,
    root_base: dict,
    root_cand: dict,
    budget: _Budget,
) -> bool:
    """True when combinator members retarget ``$ref`` and expanded content differs."""
    left_ref = left.get("$ref") if isinstance(left, dict) else None
    right_ref = right.get("$ref") if isinstance(right, dict) else None
    if left_ref == right_ref:
        return False
    if left_ref is None and right_ref is None:
        return False
    return _structural_canonical(
        _fully_expand(left, root_base, budget)
    ) != _structural_canonical(_fully_expand(right, root_cand, budget))


def _fully_expand(
    node: object,
    root: dict,
    budget: _Budget,
    stack: frozenset[str] = frozenset(),
) -> object:
    """Expand local ``$ref``s, leaving recursive targets as the original ref."""
    budget.tick()
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        ref = node["$ref"]
        if not ref.startswith("#/") or ref in stack:
            return dict(node)
        resolved = _resolve_ref(node, root)
        if resolved is node:
            return dict(node)
        return _fully_expand(resolved, root, budget, stack | {ref})
    if isinstance(node, dict):
        return {
            key: _fully_expand(value, root, budget, stack) for key, value in node.items()
        }
    if isinstance(node, list):
        return [_fully_expand(item, root, budget, stack) for item in node]
    return node


def _shared_ref_required_undeclared(
    left: object,
    right: object,
    root_base: dict,
    root_cand: dict,
    budget: _Budget,
    left_parent: object,
    right_parent: object,
) -> bool:
    resolved_left = _resolve_ref(left, root_base)
    resolved_right = _resolve_ref(right, root_cand)
    if not isinstance(resolved_left, dict) or not isinstance(resolved_right, dict):
        return False
    if not _keyword_values_differ(
        "required", resolved_left.get("required"), resolved_right.get("required")
    ):
        return False
    return _required_change_undeclared(
        resolved_left,
        resolved_right,
        root_base,
        root_cand,
        budget,
        left_parent,
        right_parent,
    )


def _required_names(value: object) -> set[str] | None:
    if value is None:
        return set()
    if not isinstance(value, list):
        return None
    names: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            return None
        names.add(item)
    return names


def _required_change_undeclared(
    left: dict,
    right: dict,
    root_base: dict,
    root_cand: dict,
    budget: _Budget,
    left_parent: object,
    right_parent: object,
) -> bool:
    left_names = _required_names(left.get("required"))
    right_names = _required_names(right.get("required"))
    if left_names is None or right_names is None:
        return True
    for name in left_names - right_names:
        if not _required_declared(left, name, root_base, budget, left_parent):
            return True
    for name in right_names - left_names:
        if not _required_declared(right, name, root_cand, budget, right_parent):
            return True
    return False


def _required_declared(
    schema: object,
    name: str,
    root: dict,
    budget: _Budget,
    parent: object,
) -> bool:
    if _schema_declares_property(schema, name, root, budget):
        return True
    return parent is not None and _schema_declares_property(parent, name, root, budget)


def _schema_declares_property(
    schema: object,
    name: str,
    root: dict,
    budget: _Budget,
    seen: set[int] | None = None,
) -> bool:
    budget.tick()
    resolved = _resolve_ref(schema, root)
    if not isinstance(resolved, dict):
        return False
    marker = id(resolved)
    visited = seen if seen is not None else set()
    if marker in visited:
        return False
    visited.add(marker)
    properties = resolved.get("properties")
    if isinstance(properties, dict) and name in properties:
        return True
    members = resolved.get("allOf")
    if isinstance(members, list):
        return any(
            _schema_declares_property(member, name, root, budget, visited)
            for member in members
        )
    return False


def _keyword_values_differ(keyword: str, left: object, right: object) -> bool:
    if keyword == "required" and isinstance(left, list) and isinstance(right, list):
        return sorted(_canonical(item) for item in left) != sorted(
            _canonical(item) for item in right
        )
    if keyword in _TEXT_STRIPPED_SCHEMA_MAPS:
        return json_values_differ(
            _without_text_and_extensions(left, names=True),
            _without_text_and_extensions(right, names=True),
        )
    return json_values_differ(left, right)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _without_text(value: object, *, names: bool = False) -> object:
    if isinstance(value, dict):
        out: dict[str, object] = {}
        for key, item in value.items():
            if names:
                out[key] = _without_text(item)
                continue
            if key in _LITERAL_VALUE_KEYS:
                out[key] = item
                continue
            if key == "links" and isinstance(item, dict):
                out[key] = {
                    name: _link_without_text(link) for name, link in item.items()
                }
                continue
            if key in _NAME_MAPS and isinstance(item, dict):
                out[key] = _without_text(item, names=True)
                continue
            if key in _TEXT_ONLY_KEYS:
                continue
            out[key] = _without_text(item)
        return out
    if isinstance(value, list):
        return [_without_text(item, names=names) for item in value]
    return value


def _without_text_and_extensions(value: object, *, names: bool = False) -> object:
    if isinstance(value, dict):
        out: dict[str, object] = {}
        for key, item in value.items():
            if names:
                out[key] = _without_text_and_extensions(item)
                continue
            if key in _LITERAL_VALUE_KEYS:
                out[key] = item
                continue
            if key == "links" and isinstance(item, dict):
                out[key] = {
                    name: _link_without_text_and_extensions(link)
                    for name, link in item.items()
                }
                continue
            if key in _NAME_MAPS and isinstance(item, dict):
                out[key] = _without_text_and_extensions(item, names=True)
                continue
            if key in _TEXT_ONLY_KEYS or str(key).startswith("x-"):
                continue
            out[key] = _without_text_and_extensions(item)
        return out
    if isinstance(value, list):
        return [_without_text_and_extensions(item, names=names) for item in value]
    return value


def _link_without_text(value: object) -> object:
    """Strip Link Object documentation and keep requestBody/parameters as-is."""
    if not isinstance(value, dict):
        return _without_text(value)
    out: dict[str, object] = {}
    for key, item in value.items():
        if key in _LINK_LITERAL_KEYS:
            out[key] = item
            continue
        if key in _TEXT_ONLY_KEYS:
            continue
        out[key] = _without_text(item)
    return out


def _link_without_text_and_extensions(value: object) -> object:
    """Strip Link Object documentation and ``x-`` fields; keep literals as-is."""
    if not isinstance(value, dict):
        return _without_text_and_extensions(value)
    out: dict[str, object] = {}
    for key, item in value.items():
        if key in _LINK_LITERAL_KEYS:
            out[key] = item
            continue
        if key in _TEXT_ONLY_KEYS or str(key).startswith("x-"):
            continue
        out[key] = _without_text_and_extensions(item)
    return out


def _servers_canonical(value: object) -> str:
    return _canonical(_without_text_and_extensions(value))


def _structural_canonical(value: object, *, names: bool = False) -> str:
    return _canonical(_without_text(value, names=names))
