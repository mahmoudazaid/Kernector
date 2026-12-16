"""PROTOCOL case minima and hash integrity (no engine accuracy from synthetics)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

SPIKE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "spikes"
    / "735-api-contract-change"
)
CASES_PATH = SPIKE_ROOT / "cases.json"
POC_DIR = SPIKE_ROOT / "poc"

sys.path.insert(0, str(POC_DIR))
from poc_core import (  # noqa: E402
    _PASSWD_LINE,
    classify_oasdiff_result,
    opaque_surface_digest,
    opaque_surfaces_differ,
)


@pytest.fixture(scope="module")
def cases_payload() -> dict:
    assert CASES_PATH.is_file(), "run scripts/generate_fixtures.py first"
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_at_least_50_content_distinct_pairs(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert len(cases) >= 50
    pairs = {(c["baseline"]["sha256"], c["candidate"]["sha256"]) for c in cases}
    assert len(pairs) >= 50


def test_bucket_and_version_minima(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    buckets = {b: sum(1 for c in cases if c["bucket"] == b) for b in {c["bucket"] for c in cases}}
    assert buckets.get("breaking", 0) >= 15
    assert buckets.get("non_breaking", 0) >= 12
    assert buckets.get("unchanged", 0) >= 5
    assert buckets.get("invalid_or_unsupported", 0) >= 10
    assert buckets.get("incomplete", 0) >= 3
    assert buckets.get("warn_only_completed", 0) >= 5
    assert buckets.get("known_engine_limit", 0) >= 5
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_0") >= 20
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_1") >= 20
    assert sum(1 for c in cases if c.get("multi_change")) >= 5


def test_fixture_hashes_match_protocol(cases_payload: dict) -> None:
    for case in cases_payload["cases"]:
        entries = [case["baseline"], case["candidate"], *case.get("referenced_files", [])]
        for entry in entries:
            path = SPIKE_ROOT / entry["path"]
            assert path.is_file(), path
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == entry["sha256"], (case["id"], entry["path"])


def test_local_ref_cases_hash_shared_schemas(cases_payload: dict) -> None:
    local = [c for c in cases_payload["cases"] if c.get("local_ref")]
    assert len(local) >= 3
    for case in local:
        assert case.get("referenced_files"), case["id"]


def test_validate_module_separates_synthetic_section() -> None:
    text = (
        SPIKE_ROOT / "poc" / "validate_evidence.py"
    ).read_text(encoding="utf-8")
    assert "synthetic_contract_tests" in text
    assert "contributes_to_engine_metrics" in text
    assert "content-distinct" in text or "content_distinct" in text


def test_passwd_pattern_matches_yaml_shortened_form() -> None:
    classic = "root:x:0:0:root:/root:/bin/bash"
    shortened = "cannot construct !!str `root:x:...` into openapi3.Schema"
    assert _PASSWD_LINE.search(classic)
    assert _PASSWD_LINE.search(shortened)


def test_empty_diff_fingerprint_mismatch_is_unconfirmed() -> None:
    mapped = classify_oasdiff_result(
        exit_code=0,
        stdout="[]\n",
        stderr="",
        timed_out=False,
        truncated=False,
        baseline_fingerprint="aaa",
        candidate_fingerprint="bbb",
    )
    assert mapped["classification"] == "unknown"
    assert mapped["reason_code"] == "unconfirmed_change"
    assert mapped["completeness"] == "complete"
    assert mapped["change_status"] == "unknown"


def _minimal_openapi(*, extra_path: dict | None = None, servers=None) -> dict:
    paths = {
        "/items": {
            "get": {
                "parameters": [
                    {
                        "name": "q",
                        "in": "query",
                        "schema": {"type": "string"},
                        "style": "form",
                        "explode": True,
                    }
                ],
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"id": {"type": "string"}},
                                }
                            }
                        },
                    }
                },
            }
        }
    }
    if extra_path is not None:
        paths.update(extra_path)
    doc: dict = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": paths,
    }
    if servers is not None:
        doc["servers"] = servers
    return doc


def test_opaque_safe_additions_do_not_mismatch() -> None:
    """New endpoints / properties / param order must stay non-opaque."""
    base = _minimal_openapi()
    # New endpoint whose parameters set style/explode.
    with_endpoint = _minimal_openapi(
        extra_path={
            "/other": {
                "get": {
                    "parameters": [
                        {
                            "name": "x",
                            "in": "query",
                            "schema": {"type": "string"},
                            "style": "form",
                            "explode": True,
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    # New optional response property named ``style``.
    with_style_prop = _minimal_openapi()
    props = with_style_prop["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["style"] = {"type": "string"}
    # New optional parameter placed before one that sets style.
    with_reordered = _minimal_openapi()
    with_reordered["paths"]["/items"]["get"]["parameters"] = [
        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
        *with_reordered["paths"]["/items"]["get"]["parameters"],
    ]
    base_raw = json.dumps(base).encode()
    for cand in (with_endpoint, with_style_prop, with_reordered):
        assert opaque_surfaces_differ(base_raw, json.dumps(cand).encode()) is False
        assert opaque_surface_digest(base_raw) is not None
        assert opaque_surface_digest(json.dumps(cand).encode()) is not None


def test_opaque_shared_residual_mismatches() -> None:
    base = _minimal_openapi(servers=[{"url": "/v1"}])
    # Path-level servers change.
    path_servers = _minimal_openapi()
    path_servers["paths"]["/items"]["servers"] = [{"url": "/v2"}]
    # allowEmptyValue flip on shared param.
    empty_flip = _minimal_openapi()
    empty_flip["paths"]["/items"]["get"]["parameters"][0]["allowEmptyValue"] = False
    base_with_empty = _minimal_openapi()
    base_with_empty["paths"]["/items"]["get"]["parameters"][0]["allowEmptyValue"] = True
    # Root servers change.
    root_servers = _minimal_openapi(servers=[{"url": "/v2"}])
    base_raw = json.dumps(base).encode()
    assert opaque_surfaces_differ(base_raw, json.dumps(root_servers).encode()) is True
    assert (
        opaque_surfaces_differ(
            json.dumps(_minimal_openapi()).encode(),
            json.dumps(path_servers).encode(),
        )
        is True
    )
    assert (
        opaque_surfaces_differ(
            json.dumps(base_with_empty).encode(),
            json.dumps(empty_flip).encode(),
        )
        is True
    )


def test_opaque_covered_leaves_are_not_mismatches() -> None:
    """info.version / maxLength / operationId are covered at locations oasdiff reports."""
    base = _minimal_openapi()
    bumped = _minimal_openapi()
    bumped["info"]["version"] = "2"
    props = bumped["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["nick"] = {"type": "string"}
    assert opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(bumped).encode()) is False

    maxlen = _minimal_openapi()
    maxlen["paths"]["/items"]["get"]["parameters"][0]["schema"]["maxLength"] = 99
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(maxlen).encode())
        is False
    )

    op_id = _minimal_openapi()
    op_id["paths"]["/items"]["get"]["operationId"] = "listItems"
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(op_id).encode())
        is False
    )


def _doc_with_header(header: dict, *, openapi: str = "3.0.3") -> dict:
    return {
        "openapi": openapi,
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {"X-Meta": header},
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"id": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }


def _doc_with_query_param(param: dict, *, openapi: str = "3.0.3") -> dict:
    return {
        "openapi": openapi,
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            **param,
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }


def _doc_with_request_body(schema: dict, *, openapi: str = "3.0.3") -> dict:
    return {
        "openapi": openapi,
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": schema}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }


def _doc_with_response_schema(schema: dict, *, openapi: str = "3.0.3") -> dict:
    return {
        "openapi": openapi,
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": schema}},
                        }
                    }
                }
            }
        },
    }


def _build_unreported_pair(case: dict) -> tuple[dict, dict]:
    openapi = case.get("openapi", "3.0.3")
    kind = case.get("kind")
    if kind == "range_response_removed":
        base = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {"description": "ok"},
                            "4XX": {"description": "client error"},
                        }
                    }
                }
            },
        }
        cand = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/other": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
        }
        return base, cand
    if kind == "callback_ref_payload":
        base = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "components": {
                "schemas": {
                    "Ev": {
                        "type": "object",
                        "properties": {"id": {"type": "string"}},
                    }
                }
            },
            "paths": {
                "/items": {
                    "post": {
                        "callbacks": {
                            "onEvent": {
                                "{$request.body#/cb}": {
                                    "post": {
                                        "requestBody": {
                                            "content": {
                                                "application/json": {
                                                    "schema": {
                                                        "$ref": "#/components/schemas/Ev"
                                                    }
                                                }
                                            }
                                        },
                                        "responses": {"200": {"description": "ok"}},
                                    }
                                }
                            }
                        },
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
        cand = json.loads(json.dumps(base))
        cand["components"]["schemas"]["Ev"]["properties"]["id"]["type"] = "integer"
        cand["paths"]["/items"]["post"]["responses"]["200"]["content"] = {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {"nick": {"type": "string"}},
                }
            }
        }
        return base, cand
    if kind == "param_content_ref":
        base = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "components": {
                "schemas": {"Q": {"type": "object", "properties": {"n": {"type": "string"}}}}
            },
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "filter",
                                "in": "query",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "#/components/schemas/Q"}
                                    }
                                },
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
        cand = json.loads(json.dumps(base))
        cand["components"]["schemas"]["Q"]["properties"]["n"]["type"] = "integer"
        return base, cand
    if kind == "ref_sibling_limit":
        base = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "components": {
                "schemas": {"S": {"type": "string"}},
            },
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {
                                    "$ref": "#/components/schemas/S",
                                    "maxLength": 30,
                                },
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
        cand = json.loads(json.dumps(base))
        cand["paths"]["/items"]["get"]["parameters"][0]["schema"]["maxLength"] = 10
        return base, cand
    if kind == "alias_ref_retarget":
        base = {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "components": {
                "schemas": {
                    "Five": {"type": "number", "multipleOf": 5},
                    "Seven": {"type": "number", "multipleOf": 7},
                    "Alias": {"$ref": "#/components/schemas/Five"},
                }
            },
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "step",
                                "in": "query",
                                "schema": {"$ref": "#/components/schemas/Alias"},
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
        cand = json.loads(json.dumps(base))
        cand["components"]["schemas"]["Alias"] = {
            "$ref": "#/components/schemas/Seven"
        }
        return base, cand
    if "base_header" in case:
        return (
            _doc_with_header(case["base_header"], openapi=openapi),
            _doc_with_header(case["cand_header"], openapi=openapi),
        )
    if "param_patch" in case:
        return (
            _doc_with_query_param(case["param_patch"], openapi=openapi),
            _doc_with_query_param(case["cand_param_patch"], openapi=openapi),
        )
    if "body_schema" in case:
        return (
            _doc_with_request_body(case["body_schema"], openapi=openapi),
            _doc_with_request_body(case["cand_body_schema"], openapi=openapi),
        )
    if "response_schema" in case:
        return (
            _doc_with_response_schema(case["response_schema"], openapi=openapi),
            _doc_with_response_schema(case["cand_response_schema"], openapi=openapi),
        )
    raise AssertionError(f"unknown case shape: {case['id']}")


def test_opaque_unreported_combinations_are_mismatches() -> None:
    """Measured oasdiff-silent keyword×location pairs must opaque-mismatch."""
    cases = json.loads(
        (Path(__file__).parent / "opaque_unreported_cases.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(cases) >= 35
    for case in cases:
        base, cand = _build_unreported_pair(case)
        # Harmless optional property next to the silent change (as in the review matrix).
        op = cand["paths"].get("/items", {}).get("get") or cand["paths"].get(
            "/items", {}
        ).get("post")
        if isinstance(op, dict) and "responses" in op:
            resp = next(iter(op["responses"].values()))
            if isinstance(resp, dict) and "$ref" not in resp:
                content = resp.setdefault("content", {}).setdefault(
                    "application/json", {"schema": {"type": "object", "properties": {}}}
                )
                schema = content.setdefault(
                    "schema", {"type": "object", "properties": {}}
                )
                if isinstance(schema, dict) and "$ref" not in schema:
                    schema.setdefault("properties", {})["nick"] = {"type": "string"}
        assert (
            opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(cand).encode())
            is True
        ), case["id"]


def test_opaque_oneof_reorder_is_not_mismatch() -> None:
    base = _doc_with_request_body(
        {
            "oneOf": [
                {"type": "object", "properties": {"kind": {"const": "cat"}}},
                {"type": "object", "properties": {"kind": {"const": "dog"}}},
            ]
        },
        openapi="3.1.0",
    )
    reordered = _doc_with_request_body(
        {
            "oneOf": [
                {"type": "object", "properties": {"kind": {"const": "bird"}}},
                {"type": "object", "properties": {"kind": {"const": "cat"}}},
                {"type": "object", "properties": {"kind": {"const": "dog"}}},
            ]
        },
        openapi="3.1.0",
    )
    assert (
        opaque_surfaces_differ(
            json.dumps(base).encode(), json.dumps(reordered).encode()
        )
        is False
    )


def test_opaque_inline_to_shared_ref_is_repeatable() -> None:
    """Inline→$ref replacements must not depend on set iteration order."""
    base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"type": "number", "multipleOf": 5},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/b": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"type": "number", "multipleOf": 7},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/c": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"type": "number", "multipleOf": 7},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
        },
    }
    cand = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "schemas": {"Step": {"type": "number", "multipleOf": 7}},
        },
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"$ref": "#/components/schemas/Step"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/b": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"$ref": "#/components/schemas/Step"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/c": {
                "get": {
                    "parameters": [
                        {
                            "name": "step",
                            "in": "query",
                            "schema": {"$ref": "#/components/schemas/Step"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
        },
    }
    base_raw = json.dumps(base).encode()
    cand_raw = json.dumps(cand).encode()
    results = {opaque_surfaces_differ(base_raw, cand_raw) for _ in range(12)}
    assert results == {True}


def test_opaque_ref_targets_and_header_content_mismatch() -> None:
    """$ref retargets and shared header content changes must opaque-mismatch."""
    base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "requestBodies": {
                "A": {
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "properties": {"f": {"type": "string", "format": "binary"}},
                            },
                            "encoding": {"f": {"explode": False}},
                        }
                    }
                },
                "B": {
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "properties": {"f": {"type": "string", "format": "binary"}},
                            },
                            "encoding": {"f": {"explode": True}},
                        }
                    }
                },
            },
            "responses": {
                "OkA": {
                    "description": "ok",
                    "headers": {
                        "X-Meta": {
                            "schema": {"type": "array", "items": {"type": "string"}},
                            "explode": False,
                        }
                    },
                },
                "OkB": {
                    "description": "ok",
                    "headers": {
                        "X-Meta": {
                            "schema": {"type": "array", "items": {"type": "string"}},
                            "explode": True,
                        }
                    },
                },
            },
            "headers": {
                "Shared": {
                    "content": {
                        "application/json": {"schema": {"type": "object"}},
                    }
                }
            },
        },
        "paths": {
            "/items": {
                "post": {
                    "requestBody": {"$ref": "#/components/requestBodies/A"},
                    "responses": {
                        "200": {"$ref": "#/components/responses/OkA"},
                        "201": {
                            "description": "created",
                            "headers": {
                                "X-Item": {
                                    "schema": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    }
                                }
                            },
                        },
                        "202": {
                            "description": "accepted",
                            "headers": {"X-Shared": {"$ref": "#/components/headers/Shared"}},
                        },
                    },
                }
            }
        },
    }
    body_retarget = json.loads(json.dumps(base))
    body_retarget["paths"]["/items"]["post"]["requestBody"] = {
        "$ref": "#/components/requestBodies/B"
    }
    assert (
        opaque_surfaces_differ(
            json.dumps(base).encode(), json.dumps(body_retarget).encode()
        )
        is True
    )

    resp_retarget = json.loads(json.dumps(base))
    resp_retarget["paths"]["/items"]["post"]["responses"]["200"] = {
        "$ref": "#/components/responses/OkB"
    }
    assert (
        opaque_surfaces_differ(
            json.dumps(base).encode(), json.dumps(resp_retarget).encode()
        )
        is True
    )

    header_items = json.loads(json.dumps(base))
    header_items["paths"]["/items"]["post"]["responses"]["201"]["headers"]["X-Item"][
        "schema"
    ]["items"]["type"] = "integer"
    assert (
        opaque_surfaces_differ(
            json.dumps(base).encode(), json.dumps(header_items).encode()
        )
        is True
    )

    shared_header = json.loads(json.dumps(base))
    shared_header["components"]["headers"]["Shared"]["content"] = {
        "application/xml": {"schema": {"type": "object"}}
    }
    assert (
        opaque_surfaces_differ(
            json.dumps(base).encode(), json.dumps(shared_header).encode()
        )
        is True
    )


def test_opaque_safe_response_body_and_security_additions() -> None:
    """Response content added / security alternative prepended are not opaque."""
    base_204 = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {"responses": {"204": {"description": "empty"}}}
            }
        },
    }
    with_body = json.loads(json.dumps(base_204))
    with_body["paths"]["/items"]["get"]["responses"]["204"]["content"] = {
        "application/json": {"schema": {"type": "object"}}
    }
    assert (
        opaque_surfaces_differ(
            json.dumps(base_204).encode(), json.dumps(with_body).encode()
        )
        is False
    )

    base_sec = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "security": [{"k": []}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    prepended = json.loads(json.dumps(base_sec))
    prepended["paths"]["/items"]["get"]["security"] = [{"b": []}, {"k": []}]
    assert (
        opaque_surfaces_differ(
            json.dumps(base_sec).encode(), json.dumps(prepended).encode()
        )
        is False
    )


def test_opaque_parameter_content_media_type_is_exact() -> None:
    base = _minimal_openapi()
    base["paths"]["/items"]["get"]["parameters"] = [
        {
            "name": "bodyish",
            "in": "query",
            "content": {
                "application/json": {"schema": {"type": "object"}},
            },
        }
    ]
    swapped = _minimal_openapi()
    swapped["paths"]["/items"]["get"]["parameters"] = [
        {
            "name": "bodyish",
            "in": "query",
            "content": {
                "application/xml": {"schema": {"type": "object"}},
            },
        }
    ]
    # Harmless optional property beside the media-type swap.
    props = swapped["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["nick"] = {"type": "string"}
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(swapped).encode())
        is True
    )


def test_opaque_property_named_content_is_not_a_map() -> None:
    base = _minimal_openapi()
    props = base["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["content"] = {"type": "object"}
    with_xml = _minimal_openapi()
    wprops = with_xml["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    wprops["content"] = {"type": "object", "xml": {"name": "Payload"}}
    wprops["other"] = {"type": "string"}
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(with_xml).encode())
        is True
    )


def test_opaque_components_parameters_additions_ignored() -> None:
    base = _minimal_openapi()
    base["components"] = {
        "parameters": {
            "Q": {"name": "q", "in": "query", "schema": {"type": "string"}},
        }
    }
    cand = _minimal_openapi()
    cand["components"] = {
        "parameters": {
            "Q": {"name": "q", "in": "query", "schema": {"type": "string"}},
            "Limit": {"name": "limit", "in": "query", "schema": {"type": "integer"}},
        }
    }
    cand["paths"]["/other"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(cand).encode()) is False


def test_opaque_param_ref_resolve_before_match() -> None:
    base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "parameters": {
                "Styled": {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": "string"},
                    "style": "form",
                    "explode": True,
                }
            }
        },
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"$ref": "#/components/parameters/Styled"}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    inserted = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": base["components"],
        "paths": {
            "/items": {
                "get": {
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                        {"$ref": "#/components/parameters/Styled"},
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(inserted).encode())
        is False
    )
    exploded = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "parameters": {
                "Styled": {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": "string"},
                    "style": "form",
                    "explode": False,
                }
            }
        },
        "paths": base["paths"],
    }
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(exploded).encode())
        is True
    )


def test_info_plus_opaque_mismatch_is_unconfirmed() -> None:
    info_item = [
        {
            "id": "response-optional-property-added",
            "text": "added optional property",
            "level": 1,
            "operation": "GET",
            "path": "/items/0",
        }
    ]
    mapped = classify_oasdiff_result(
        exit_code=0,
        stdout=json.dumps(info_item),
        stderr="",
        timed_out=False,
        truncated=False,
        baseline_fingerprint="aaa",
        candidate_fingerprint="bbb",
        baseline_opaque="opaque-a",
        candidate_opaque="opaque-b",
    )
    assert mapped["classification"] == "unknown"
    assert mapped["reason_code"] == "unconfirmed_change"
    assert mapped["change_status"] == "unknown"
    assert mapped["changes"]


def test_validate_evidence_passes_on_committed_artifacts(tmp_path: Path) -> None:
    """CI guard: committed evidence must keep PROTOCOL gates green.

    Writes the recomputed report to ``tmp_path`` so a wrong committed
    ``gate_report.json`` is not silently rewritten. Asserts the committed
    report matches the validator output.
    """
    validate_path = SPIKE_ROOT / "poc" / "validate_evidence.py"
    committed = SPIKE_ROOT / "evidence" / "gate_report.json"
    assert validate_path.is_file()
    assert committed.is_file(), "committed gate_report.json is required"
    committed_report = json.loads(committed.read_text(encoding="utf-8"))
    sys.path.insert(0, str(POC_DIR))
    import validate_evidence as ve  # noqa: E402

    out_path = tmp_path / "gate_report.json"
    code = ve.main(report_path=out_path)
    assert code == 0, "validate_evidence.py must exit 0 on committed evidence"
    recomputed = json.loads(out_path.read_text(encoding="utf-8"))
    assert recomputed == committed_report
