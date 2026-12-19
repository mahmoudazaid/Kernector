"""Sweep the pinned oasdiff image and write ``coverage_matrix.json``.

Each keyword×location pair is mutated in a minimal OpenAPI document. A pair
is ``covered`` only when every swept variant is reported in both directions,
otherwise ``unreported``. Run from the repository root with the digest already
present:

    uv run python -m infrastructure.contract_change.generate_coverage_matrix
"""

from __future__ import annotations

import json
from pathlib import Path

from infrastructure.contract_change.profile import (
    APPROVED_DIGEST,
    COVERAGE_MATRIX_ID,
    ENGINE_VERSION,
    IMAGE_REF,
)
from infrastructure.contract_change.runner import OfflineOasdiffRunner

_OUT = Path(__file__).resolve().parent / "coverage_matrix.json"

_KEYWORDS: dict[str, tuple[object, object]] = {
    "type": ("string", "integer"),
    "format": ("email", "uuid"),
    "pattern": ("^a", "^b"),
    "minLength": (1, 2),
    "maxLength": (8, 4),
    "minimum": (1, 2),
    "maximum": (8, 4),
    "exclusiveMinimum": (1, 2),
    "exclusiveMaximum": (8, 4),
    "default": ("a", "b"),
    "enum": (["a"], ["a", "b"]),
    "nullable": (False, True),
    "readOnly": (False, True),
    "writeOnly": (False, True),
    "const": ("a", "b"),
    "multipleOf": (2, 4),
    "uniqueItems": (False, True),
    "additionalProperties": (True, False),
    "minItems": (1, 2),
    "maxItems": (8, 4),
    "minProperties": (1, 2),
    "maxProperties": (8, 4),
    "required": (["x"], ["x", "y"]),
    "$ref": ("#/components/schemas/A", "#/components/schemas/B"),
    "items.type": ("string", "integer"),
}

_SCHEMA_LOCATIONS = (
    "body_root_schema",
    "request_property",
    "response_body_schema",
    "response_property",
    "response_header_schema",
    "query_parameter_schema",
    "header_parameter_schema",
    "path_parameter_schema",
    "cookie_parameter_schema",
    "query_parameter_combinator_schema",
    "header_parameter_combinator_schema",
    "path_parameter_combinator_schema",
    "cookie_parameter_combinator_schema",
)
_PROPERTY_LOCATIONS = (
    "request_property",
    "response_property",
    "response_header_schema",
    "query_parameter_schema",
    "header_parameter_schema",
    "path_parameter_schema",
    "cookie_parameter_schema",
    "query_parameter_combinator_schema",
    "header_parameter_combinator_schema",
    "path_parameter_combinator_schema",
    "cookie_parameter_combinator_schema",
)
_COMBINATORS = ("oneOf", "anyOf", "allOf")


def _schema(keyword: str, value: object) -> dict:
    if keyword == "type":
        return {"type": value}
    if keyword == "$ref":
        return {"$ref": value}
    if keyword == "items.type":
        return {"type": "array", "items": {"type": value}}
    if keyword == "required":
        return {
            "type": "object",
            "properties": {"x": {"type": "string"}, "y": {"type": "string"}},
            "required": value,
        }
    if keyword in {"minItems", "maxItems", "uniqueItems"}:
        schema: dict[str, object] = {"type": "array", "items": {"type": "string"}}
        schema[keyword] = value
        return schema
    if keyword in {"minProperties", "maxProperties", "additionalProperties"}:
        schema = {
            "type": "object",
            "properties": {"x": {"type": "string"}},
        }
        schema[keyword] = value
        return schema
    if keyword in {
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "enum",
        "default",
        "const",
    }:
        return {"type": "string", keyword: value}
    if keyword in {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
    }:
        return {"type": "integer", keyword: value}
    return {"type": "string", keyword: value}


def _wrap(location: str, schema: dict) -> dict:
    path_item: dict
    if location == "body_root_schema":
        path_item = {
            "post": {
                "requestBody": {
                    "content": {"application/json": {"schema": schema}}
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
        path = "/a"
    elif location == "request_property":
        path_item = {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {"x": schema},
                            }
                        }
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
        path = "/a"
    elif location == "response_body_schema":
        path_item = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": schema}},
                    }
                }
            }
        }
        path = "/a"
    elif location == "response_property":
        path_item = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"x": schema},
                                }
                            }
                        },
                    }
                }
            }
        }
        path = "/a"
    elif location == "response_header_schema":
        path_item = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "headers": {"X-Test": {"schema": schema}},
                    }
                }
            }
        }
        path = "/a"
    elif location.endswith("_parameter_combinator_schema"):
        location_in = location.split("_", 1)[0]
        name = "id" if location_in == "path" else "q"
        path = "/a/{id}" if location_in == "path" else "/a"
        param = {
            "name": name,
            "in": location_in,
            "required": location_in == "path",
            "schema": {
                "oneOf": [
                    {"$ref": "#/components/schemas/Target"},
                    {"type": "boolean"},
                ]
            },
        }
        path_item = {
            "get": {
                "parameters": [param],
                "responses": {"200": {"description": "ok"}},
            }
        }
        document = {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {path: path_item},
            "components": {
                "schemas": {
                    "A": {"type": "string"},
                    "B": {"type": "integer"},
                    "Target": schema,
                }
            },
        }
        return document
    elif location.endswith("_parameter_schema"):
        location_in = location.split("_", 1)[0]
        name = "id" if location_in == "path" else "q"
        path = "/a/{id}" if location_in == "path" else "/a"
        param = {
            "name": name,
            "in": location_in,
            "required": location_in == "path",
            "schema": schema,
        }
        path_item = {
            "get": {
                "parameters": [param],
                "responses": {"200": {"description": "ok"}},
            }
        }
    else:
        raise ValueError(location)
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {path: path_item},
        "components": {
            "schemas": {
                "A": {"type": "string"},
                "B": {"type": "integer"},
            }
        },
    }
    return document


def _structural_docs() -> list[tuple[str, str, dict, dict]]:
    base_path = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
    }
    added = json.loads(json.dumps(base_path))
    added["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    removed = json.loads(json.dumps(base_path))
    body_optional = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "post": {
                    "requestBody": {
                        "required": False,
                        "content": {
                            "application/json": {"schema": {"type": "string"}}
                        },
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    body_required = json.loads(json.dumps(body_optional))
    body_required["paths"]["/a"]["post"]["requestBody"]["required"] = True
    status_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "responses": {
                        "200": {"description": "ok"},
                        "400": {"description": "bad"},
                    }
                }
            }
        },
    }
    status_removed = json.loads(json.dumps(status_base))
    del status_removed["paths"]["/a"]["get"]["responses"]["400"]
    security_base = json.loads(json.dumps(base_path))
    security_base["security"] = [{"key": []}]
    security_base["components"] = {
        "securitySchemes": {"key": {"type": "apiKey", "name": "k", "in": "header"}}
    }
    security_removed = json.loads(json.dumps(security_base))
    security_removed["security"] = []
    param_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    param_removed = json.loads(json.dumps(param_base))
    param_removed["paths"]["/a"]["get"]["parameters"] = []
    explode_base = json.loads(json.dumps(param_base))
    explode_base["paths"]["/a"]["get"]["parameters"][0]["explode"] = False
    explode_changed = json.loads(json.dumps(explode_base))
    explode_changed["paths"]["/a"]["get"]["parameters"][0]["explode"] = True
    style_base = json.loads(json.dumps(param_base))
    style_base["paths"]["/a"]["get"]["parameters"][0]["style"] = "form"
    style_changed = json.loads(json.dumps(style_base))
    style_changed["paths"]["/a"]["get"]["parameters"][0]["style"] = "spaceDelimited"
    servers_base = json.loads(json.dumps(base_path))
    servers_base["servers"] = [{"url": "https://a.example"}]
    servers_changed = json.loads(json.dumps(servers_base))
    servers_changed["servers"] = [{"url": "https://b.example"}]
    webhook_base = json.loads(json.dumps(base_path))
    webhook_changed = json.loads(json.dumps(webhook_base))
    webhook_changed["webhooks"] = {
        "ping": {"post": {"responses": {"200": {"description": "ok"}}}}
    }
    return [
        ("webhooks", "changed", webhook_base, webhook_changed),
        ("path", "added", base_path, added),
        ("path", "removed", added, base_path),
        ("request_body", "required", body_optional, body_required),
        ("response_status", "removed", status_base, status_removed),
        ("security", "removed", security_base, security_removed),
        ("parameter", "removed", param_base, param_removed),
        ("query_parameter", "explode", explode_base, explode_changed),
        ("query_parameter", "style", style_base, style_changed),
        ("servers", "url", servers_base, servers_changed),
    ]


def _object_schema(*names: str) -> dict:
    return {
        "type": "object",
        "properties": {name: {"type": "string"} for name in names},
    }


def _combinator_schema(combinator: str, *types: str) -> dict:
    return {combinator: [{"type": item} for item in types]}


def _combinator_object_schema(combinator: str, *names: str) -> dict:
    return {combinator: [_object_schema(name) for name in names]}


def _schema_shape_docs() -> list[tuple[str, str, dict, dict]]:
    """Properties, combinators, and combinator ``$ref`` retargets, both directions."""
    docs: list[tuple[str, str, dict, dict]] = []
    for location in _PROPERTY_LOCATIONS:
        fewer = _wrap(location, _object_schema("x"))
        more = _wrap(location, _object_schema("x", "y"))
        docs.append((location, "properties", fewer, more))
        docs.append((location, "properties", more, fewer))
    for location in _SCHEMA_LOCATIONS:
        for combinator in _COMBINATORS:
            two = _wrap(location, _combinator_schema(combinator, "string", "integer"))
            three = _wrap(
                location, _combinator_schema(combinator, "string", "integer", "boolean")
            )
            docs.append((location, combinator, two, three))
            docs.append((location, combinator, three, two))
            two_obj = _wrap(location, _combinator_object_schema(combinator, "a", "b"))
            three_obj = _wrap(
                location, _combinator_object_schema(combinator, "a", "b", "c")
            )
            docs.append((location, combinator, two_obj, three_obj))
            docs.append((location, combinator, three_obj, two_obj))
            plain = _wrap(location, {"type": "string"})
            limited = _wrap(
                location,
                {
                    "type": "string",
                    combinator: [{"maxLength": 5}, {"maxLength": 9}],
                },
            )
            docs.append((location, combinator, plain, limited))
            docs.append((location, combinator, limited, plain))
            ref_before = _wrap(
                location,
                {
                    combinator: [
                        {"$ref": "#/components/schemas/A"},
                        {"type": "boolean"},
                    ]
                },
            )
            ref_after = _wrap(
                location,
                {
                    combinator: [
                        {"$ref": "#/components/schemas/B"},
                        {"type": "boolean"},
                    ]
                },
            )
            docs.append((location, "combinator.$ref", ref_before, ref_after))
            docs.append((location, "combinator.$ref", ref_after, ref_before))
    return docs


def _reported(runner: OfflineOasdiffRunner, baseline: dict, candidate: dict) -> bool:
    run = runner.run_changelog(
        baseline=json.dumps(baseline).encode("utf-8"),
        candidate=json.dumps(candidate).encode("utf-8"),
        timeout_seconds=30,
    )
    if run.transient or run.timed_out:
        raise RuntimeError(run.transient_message or "engine sweep failed")
    text = run.stdout.strip()
    if not text:
        return False
    parsed = json.loads(text)
    return isinstance(parsed, list) and bool(parsed)


def generate() -> dict:
    runner = OfflineOasdiffRunner()
    reported: dict[tuple[str, str], bool] = {}

    def _record(location: str, keyword: str, baseline: dict, candidate: dict) -> None:
        pair = (location, keyword)
        hit = _reported(runner, baseline, candidate)
        reported[pair] = hit if pair not in reported else reported[pair] and hit

    for location, keyword, baseline, candidate in _structural_docs():
        _record(location, keyword, baseline, candidate)
    for location, keyword, baseline, candidate in _schema_shape_docs():
        _record(location, keyword, baseline, candidate)
    for location in _SCHEMA_LOCATIONS:
        for keyword, (before, after) in _KEYWORDS.items():
            baseline = _wrap(location, _schema(keyword, before))
            candidate = _wrap(location, _schema(keyword, after))
            _record(location, keyword, baseline, candidate)
            _record(location, keyword, candidate, baseline)
    covered = [
        {"location": location, "keyword": keyword}
        for (location, keyword), hit in reported.items()
        if hit
    ]
    unreported = [
        {"location": location, "keyword": keyword}
        for (location, keyword), hit in reported.items()
        if not hit
    ]
    covered.sort(key=lambda row: (row["location"], row["keyword"]))
    unreported.sort(key=lambda row: (row["location"], row["keyword"]))
    return {
        "matrix_id": COVERAGE_MATRIX_ID,
        "engine": f"oasdiff@{ENGINE_VERSION}",
        "image": IMAGE_REF,
        "digest": APPROVED_DIGEST,
        "generator": "infrastructure/contract_change/generate_coverage_matrix.py",
        "covered": covered,
        "unreported": unreported,
    }


def main() -> None:
    payload = generate()
    _OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {_OUT} covered={len(payload['covered'])} "
        f"unreported={len(payload['unreported'])}"
    )


if __name__ == "__main__":
    main()
