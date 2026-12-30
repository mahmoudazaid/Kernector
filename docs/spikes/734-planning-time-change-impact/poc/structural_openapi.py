"""Deterministic structural OpenAPI comparison for evaluation variant O4.

Compares paths, operations, parameters, schemas, required lists, security,
enums, and types. Documentation-only keys are ignored for compatibility.
"""

from __future__ import annotations

from typing import Any

_DOC_KEYS = frozenset(
    {
        "description",
        "summary",
        "example",
        "examples",
        "externalDocs",
        "title",
        "tags",
    }
)
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def strip_docs(value: Any, *, parent_key: str | None = None) -> Any:
    """Return a copy of an OpenAPI document without documentation-only keys.

    Property names inside a ``properties`` map are schema fields, not
    documentation keys, even when they are named ``title``, ``description``,
    or ``tags``.

    Args:
        value (Any): Parsed OpenAPI object.
        parent_key (str | None): Enclosing object key, used to preserve
            schema property names.

    Returns:
        Any: Structure with documentation keys removed.
    """
    if isinstance(value, dict):
        if parent_key == "properties":
            return {key: strip_docs(item) for key, item in value.items()}
        return {
            key: strip_docs(item, parent_key=str(key))
            for key, item in value.items()
            if str(key) not in _DOC_KEYS
        }
    if isinstance(value, list):
        return [strip_docs(item) for item in value]
    return value


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _schemas(document: dict[str, Any]) -> dict[str, Any]:
    components = _as_dict(document.get("components"))
    if components.get("schemas"):
        return _as_dict(components.get("schemas"))
    return _as_dict(document.get("definitions"))


def _security_schemes(document: dict[str, Any]) -> dict[str, Any]:
    components = _as_dict(document.get("components"))
    if components.get("securitySchemes"):
        return _as_dict(components.get("securitySchemes"))
    return _as_dict(document.get("securityDefinitions"))


def _is_success_status(code: str) -> bool:
    return str(code).startswith("2")


def _parameters(operation: dict[str, Any], path_item: dict[str, Any]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for source in (path_item.get("parameters"), operation.get("parameters")):
        if isinstance(source, list):
            collected.extend(item for item in source if isinstance(item, dict))
    return collected


def _param_key(parameter: dict[str, Any]) -> tuple[str, str]:
    return (str(parameter.get("in") or ""), str(parameter.get("name") or ""))


def _schema_type(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return f"$ref:{schema['$ref']}"
    declared = schema.get("type")
    if isinstance(declared, list):
        return ",".join(str(item) for item in declared)
    return str(declared or "")


def compare_openapi(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare two parsed OpenAPI or Swagger documents.

    Args:
        baseline (dict[str, Any]): Baseline specification.
        candidate (dict[str, Any]): Candidate specification.

    Returns:
        dict[str, Any]: Structural change identifiers and compatibility flags.
    """
    changes: list[str] = []
    details: list[str] = []
    base_paths = _as_dict(baseline.get("paths"))
    cand_paths = _as_dict(candidate.get("paths"))
    for path in sorted(set(base_paths) - set(cand_paths)):
        changes.append("api-path-removed-without-deprecation")
        details.append(f"removed path {path}")
    for path in sorted(set(cand_paths) - set(base_paths)):
        changes.append("api-path-added")
        details.append(f"added path {path}")
    for path in sorted(set(base_paths) & set(cand_paths)):
        base_item = _as_dict(base_paths.get(path))
        cand_item = _as_dict(cand_paths.get(path))
        for method in _HTTP_METHODS:
            base_op = base_item.get(method)
            cand_op = cand_item.get(method)
            if isinstance(base_op, dict) and not isinstance(cand_op, dict):
                changes.append("api-path-removed-without-deprecation")
                details.append(f"removed {method.upper()} {path}")
                continue
            if isinstance(cand_op, dict) and not isinstance(base_op, dict):
                changes.append("api-path-added")
                details.append(f"added {method.upper()} {path}")
                continue
            if not isinstance(base_op, dict) or not isinstance(cand_op, dict):
                continue
            if not bool(base_op.get("deprecated")) and bool(cand_op.get("deprecated")):
                changes.append("endpoint-deprecated")
                details.append(f"deprecated {method.upper()} {path}")
            base_responses = set(str(key) for key in _as_dict(base_op.get("responses")))
            cand_responses = set(str(key) for key in _as_dict(cand_op.get("responses")))
            for code in sorted(cand_responses - base_responses):
                if _is_success_status(code):
                    changes.append("response-success-status-added")
                    details.append(f"added success status {code} on {method.upper()} {path}")
                else:
                    changes.append("response-non-success-status-added")
                    details.append(f"added non-success status {code} on {method.upper()} {path}")
            for code in sorted(base_responses - cand_responses):
                if _is_success_status(code):
                    changes.append("response-success-status-removed")
                    details.append(f"removed success status {code} on {method.upper()} {path}")
            base_params = {_param_key(item): item for item in _parameters(base_op, base_item)}
            cand_params = {_param_key(item): item for item in _parameters(cand_op, cand_item)}
            for key in sorted(set(base_params) - set(cand_params)):
                changes.append("request-parameter-removed")
                details.append(f"removed {key[0]} parameter {key[1]} on {method.upper()} {path}")
            for key in sorted(set(cand_params) - set(base_params)):
                added = cand_params[key]
                if added.get("required"):
                    changes.append("request-parameter-became-required")
                    details.append(
                        f"added required {key[0]} parameter {key[1]} on {method.upper()} {path}"
                    )
                else:
                    changes.append("request-parameter-added")
                    details.append(
                        f"added optional {key[0]} parameter {key[1]} on {method.upper()} {path}"
                    )
            for key in sorted(set(base_params) & set(cand_params)):
                before = base_params[key]
                after = cand_params[key]
                if not before.get("required") and after.get("required"):
                    changes.append("request-parameter-became-required")
                    details.append(f"parameter {key[1]} became required on {method.upper()} {path}")
                if _schema_type(_as_dict(before.get("schema") or before)) != _schema_type(
                    _as_dict(after.get("schema") or after)
                ):
                    changes.append("request-parameter-type-changed")
                    details.append(f"parameter {key[1]} type changed on {method.upper()} {path}")
                before_enum = before.get("enum") or _as_dict(before.get("schema")).get("enum")
                after_enum = after.get("enum") or _as_dict(after.get("schema")).get("enum")
                if isinstance(before_enum, list) and isinstance(after_enum, list):
                    if set(before_enum) - set(after_enum):
                        changes.append("request-parameter-enum-value-removed")
                        details.append(f"parameter {key[1]} enum restricted on {method.upper()} {path}")

    base_schemas = _schemas(baseline)
    cand_schemas = _schemas(candidate)
    for name in sorted(set(base_schemas) - set(cand_schemas)):
        changes.append("api-schema-removed")
        details.append(f"removed schema {name}")
    for name in sorted(set(cand_schemas) - set(base_schemas)):
        changes.append("api-schema-added")
        details.append(f"added schema {name}")
    for name in sorted(set(base_schemas) & set(cand_schemas)):
        before = _as_dict(base_schemas.get(name))
        after = _as_dict(cand_schemas.get(name))
        before_req = set(before.get("required") or [])
        after_req = set(after.get("required") or [])
        for field in sorted(after_req - before_req):
            changes.append("request-property-became-required")
            details.append(f"schema {name} property {field} became required")
        for field in sorted(before_req - after_req):
            changes.append("request-property-became-optional")
            details.append(f"schema {name} property {field} became optional")
        before_props = _as_dict(before.get("properties"))
        after_props = _as_dict(after.get("properties"))
        for field in sorted(set(before_props) - set(after_props)):
            changes.append("request-property-removed")
            details.append(f"schema {name} removed property {field}")
        for field in sorted(set(after_props) - set(before_props)):
            changes.append("request-property-added")
            details.append(f"schema {name} added property {field}")
        for field in sorted(set(before_props) & set(after_props)):
            left = _as_dict(before_props.get(field))
            right = _as_dict(after_props.get(field))
            if _schema_type(left) != _schema_type(right):
                changes.append("request-property-type-changed")
                details.append(f"schema {name} property {field} type changed")
            if isinstance(left.get("enum"), list) and isinstance(right.get("enum"), list):
                if set(left["enum"]) - set(right["enum"]):
                    changes.append("request-property-enum-value-removed")
                    details.append(f"schema {name} property {field} enum restricted")

    base_security = baseline.get("security") or []
    cand_security = candidate.get("security") or []
    if not base_security and cand_security:
        changes.append("api-global-security-added")
        details.append("introduced a global security requirement")
    elif base_security != cand_security and cand_security:
        if any(item not in base_security for item in cand_security):
            changes.append("api-security-requirement-added")
            details.append("security requirements changed")

    base_schemes = _security_schemes(baseline)
    cand_schemes = _security_schemes(candidate)
    for name in sorted(set(cand_schemes) - set(base_schemes)):
        changes.append("api-security-component-added")
        details.append(f"added security scheme {name}")

    stripped_equal = strip_docs(baseline) == strip_docs(candidate)
    unique = list(dict.fromkeys(changes))
    return {
        "change_ids": unique,
        "details": details,
        "docs_only": stripped_equal and baseline != candidate,
        "unchanged": baseline == candidate or (stripped_equal and not unique),
        "stripped_equal": stripped_equal,
    }
