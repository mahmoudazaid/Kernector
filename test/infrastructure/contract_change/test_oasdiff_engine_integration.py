"""Pinned oasdiff image integration.

Local runs skip when the digest is not present. CI must set
``OASDIFF_INTEGRATION=1`` after pre-pulling the pin; a missing image then
fails this suite instead of skipping.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from domain.contract_change.models import CompatibilityClassification, Completeness
from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.profile import APPROVED_DIGEST, IMAGE_REF
from infrastructure.contract_change.runner import OfflineOasdiffRunner, build_docker_argv
from test.domain.contract_change.conftest import make_document, make_spec

pytestmark = pytest.mark.oasdiff_engine


def _image_present() -> bool:
    if shutil.which("docker") is None:
        return False
    completed = subprocess.run(
        ["docker", "image", "inspect", IMAGE_REF, "--format", "{{json .RepoDigests}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and APPROVED_DIGEST in completed.stdout


@pytest.fixture(scope="module", autouse=True)
def _require_pinned_image() -> None:
    if _image_present():
        return
    if os.environ.get("OASDIFF_INTEGRATION") == "1":
        pytest.fail(
            "OASDIFF_INTEGRATION=1 but the pinned image is missing. "
            f"CI must pre-pull {IMAGE_REF} (--pull=never is used at compare time)."
        )
    pytest.skip(
        "pinned oasdiff image is not present locally; CI sets OASDIFF_INTEGRATION=1"
    )


def _openapi(paths: dict) -> bytes:
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
        }
    ).encode("utf-8")


def _production_flags(stage_dir: Path, *, name: str) -> list[str]:
    argv = build_docker_argv(stage_dir=stage_dir, name=name)
    image_index = argv.index(IMAGE_REF)
    return argv[2:image_index]


def _compare(baseline: bytes, candidate: bytes):
    return OasdiffContractChangeSource(
        OfflineOasdiffRunner(), timeout_seconds=30
    ).compare(
        baseline=make_spec(make_document(baseline)),
        candidate=make_spec(make_document(candidate)),
    )


def test_common_safe_schema_changes_stay_non_breaking() -> None:
    response_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"x": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    optional_added = json.loads(json.dumps(response_base))
    optional_added["paths"]["/a"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]["y"] = {"type": "string"}
    optional_removed_base = json.loads(json.dumps(optional_added))
    required_added = json.loads(json.dumps(optional_added))
    required_added["paths"]["/a"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["required"] = ["y"]
    oneof_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "oneOf": [{"type": "string"}, {"type": "integer"}]
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    oneof_added = json.loads(json.dumps(oneof_base))
    oneof_added["paths"]["/a"]["post"]["requestBody"]["content"]["application/json"][
        "schema"
    ]["oneOf"].append({"type": "boolean"})
    query_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "type": "object",
                                "properties": {"x": {"type": "string"}},
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    query_added = json.loads(json.dumps(query_base))
    query_added["paths"]["/a"]["get"]["parameters"][0]["schema"]["properties"]["y"] = {
        "type": "string"
    }
    callback_base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "post": {
                    "callbacks": {
                        "cb": {
                            "{$request.body#/url}": {
                                "post": {
                                    "responses": {"200": {"description": "ok"}}
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    callback_changed = json.loads(json.dumps(callback_base))
    callback_changed["paths"]["/a"]["post"]["callbacks"]["cb"]["{$request.body#/url}"][
        "post"
    ]["responses"]["200"]["description"] = "okay"
    callback_changed["paths"]["/b"] = {
        "get": {"responses": {"200": {"description": "ok"}}}
    }
    cases = (
        (response_base, optional_added),
        (optional_removed_base, response_base),
        (response_base, required_added),
        (oneof_base, oneof_added),
        (query_base, query_added),
        (callback_base, callback_changed),
    )
    for baseline, candidate in cases:
        evidence = _compare(
            json.dumps(baseline).encode("utf-8"),
            json.dumps(candidate).encode("utf-8"),
        )
        assert evidence.classification is CompatibilityClassification.NON_BREAKING
        assert "coverage_matrix_miss" not in evidence.comparison_limitations


def test_dropped_parameter_object_oneof_member_is_never_non_breaking() -> None:
    def _object(name: str) -> dict:
        return {"type": "object", "properties": {name: {"type": "string"}}}

    def _spec(members: list[dict], *, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "filter",
                            "in": "query",
                            "schema": {"oneOf": members},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec([_object("a"), _object("b"), _object("c")], extra=False),
        _spec([_object("a"), _object("b")], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_added_parameter_anyof_limits_are_never_non_breaking() -> None:
    def _spec(*, limited: bool, extra: bool) -> bytes:
        schema: dict[str, object] = {"type": "string"}
        if limited:
            schema = {
                "type": "string",
                "anyOf": [{"maxLength": 5}, {"maxLength": 9}],
            }
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {"name": "q", "in": "query", "schema": schema}
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec(limited=False, extra=False),
        _spec(limited=True, extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_retargeted_parameter_oneof_ref_is_never_non_breaking() -> None:
    def _spec(schema_name: str, *, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "oneOf": [
                                    {"$ref": f"#/components/schemas/{schema_name}"},
                                    {"type": "boolean"},
                                ]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {
                    "schemas": {
                        "StatusV1": {"type": "string", "enum": ["a", "b", "c"]},
                        "StatusV2": {"type": "string", "enum": ["a", "b"]},
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec("StatusV1", extra=False),
        _spec("StatusV2", extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_edit_behind_unchanged_parameter_combinator_ref_is_never_non_breaking() -> None:
    def _object(name: str) -> dict:
        return {"type": "object", "properties": {name: {"type": "string"}}}

    def _spec(members: list[dict], *, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "oneOf": [
                                    {"$ref": "#/components/schemas/Filter"},
                                    {"type": "boolean"},
                                ]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {"schemas": {"Filter": {"oneOf": members}}},
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec([_object("a"), _object("b"), _object("c")], extra=False),
        _spec([_object("a"), _object("b")], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_tighter_limit_behind_parameter_combinator_ref_is_never_non_breaking() -> None:
    def _spec(*, max_length: int, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "oneOf": [
                                    {"$ref": "#/components/schemas/Name"},
                                    {"type": "boolean"},
                                ]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {
                    "schemas": {"Name": {"type": "string", "maxLength": max_length}}
                },
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec(max_length=20, extra=False),
        _spec(max_length=5, extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_nested_enum_drop_with_retargeted_combinator_ref_is_never_non_breaking() -> None:
    def _spec(*, schema_name: str, enum: list[str], extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "oneOf": [
                                    {"$ref": f"#/components/schemas/{schema_name}"},
                                    {"type": "boolean"},
                                ]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {
                    "schemas": {
                        "Status": {"type": "string", "enum": enum},
                        "FilterV1": {
                            "type": "object",
                            "properties": {
                                "status": {"$ref": "#/components/schemas/Status"}
                            },
                        },
                        "FilterV2": {
                            "type": "object",
                            "properties": {
                                "status": {"$ref": "#/components/schemas/Status"}
                            },
                        },
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec(schema_name="FilterV1", enum=["a", "b", "c"], extra=False),
        _spec(schema_name="FilterV2", enum=["a", "b"], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_tags_property_narrowing_with_retargeted_combinator_ref_is_never_non_breaking() -> (
    None
):
    def _spec(*, schema_name: str, enum: list[str], extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {
                                "oneOf": [
                                    {"$ref": f"#/components/schemas/{schema_name}"},
                                    {"type": "boolean"},
                                ]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {
                    "schemas": {
                        "FilterV1": {
                            "type": "object",
                            "properties": {
                                "tags": {"type": "string", "enum": enum}
                            },
                        },
                        "FilterV2": {
                            "type": "object",
                            "properties": {
                                "tags": {"type": "string", "enum": enum}
                            },
                        },
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(
        _spec(schema_name="FilterV1", enum=["a", "b", "c"], extra=False),
        _spec(schema_name="FilterV2", enum=["a", "b"], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_text_named_callback_schema_change_is_never_non_breaking() -> None:
    def spec(*, enum: list[str], extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "post": {
                    "callbacks": {
                        "tags": {
                            "{$request.body#/url}": {
                                "post": {
                                    "requestBody": {
                                        "content": {
                                            "application/json": {
                                                "schema": {
                                                    "type": "string",
                                                    "enum": enum,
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
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    evidence = _compare(
        spec(enum=["a", "b", "c"], extra=False),
        spec(enum=["a", "b"], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_text_named_encoding_header_change_is_never_non_breaking() -> None:
    def spec(*, enum: list[str], extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "post": {
                    "requestBody": {
                        "content": {
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"tags": {"type": "string"}},
                                },
                                "encoding": {
                                    "tags": {
                                        "headers": {
                                            "X-Tag": {
                                                "schema": {
                                                    "type": "string",
                                                    "enum": enum,
                                                }
                                            }
                                        }
                                    }
                                },
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    evidence = _compare(
        spec(enum=["a", "b", "c"], extra=False),
        spec(enum=["a", "b"], extra=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_text_named_link_parameter_change_is_never_non_breaking() -> None:
    def spec(
        *,
        param: str,
        expr: str,
        include: bool = True,
        extra: bool = False,
        via_ref: bool = False,
        callback: bool = False,
    ) -> bytes:
        link: dict[str, object] = {"operationId": "getUser"}
        if include:
            link["parameters"] = {param: expr}
        else:
            link["parameters"] = {}
        response_link: object = (
            {"$ref": "#/components/links/UserLink"} if via_ref else link
        )
        paths: dict[str, object] = {
            "/users/{id}": {
                "get": {
                    "operationId": "getUser",
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if callback:
            paths["/a"] = {
                "post": {
                    "callbacks": {
                        "onEvent": {
                            "{$request.body#/url}": {
                                "post": {
                                    "responses": {
                                        "200": {
                                            "description": "ok",
                                            "links": {"Next": response_link},
                                        }
                                    }
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        else:
            paths["/users"] = {
                "get": {
                    "responses": {
                        "200": {"description": "ok", "links": {"User": response_link}}
                    }
                }
            }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        document: dict[str, object] = {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
        }
        if via_ref:
            document["components"] = {"links": {"UserLink": link}}
        return json.dumps(document).encode("utf-8")

    for via_ref in (False, True):
        for callback in (False, True):
            for param in ("x-tenant", "tags"):
                changed = _compare(
                    spec(
                        param=param,
                        expr="$response.body#/id",
                        via_ref=via_ref,
                        callback=callback,
                    ),
                    spec(
                        param=param,
                        expr="$response.body#/userId",
                        extra=True,
                        via_ref=via_ref,
                        callback=callback,
                    ),
                )
                removed = _compare(
                    spec(
                        param=param,
                        expr="$response.body#/id",
                        via_ref=via_ref,
                        callback=callback,
                    ),
                    spec(
                        param=param,
                        expr="$response.body#/id",
                        include=False,
                        extra=True,
                        via_ref=via_ref,
                        callback=callback,
                    ),
                )
                assert (
                    changed.classification
                    is not CompatibilityClassification.NON_BREAKING
                )
                assert (
                    removed.classification
                    is not CompatibilityClassification.NON_BREAKING
                )


def test_shared_example_and_nested_description_edits_stay_non_breaking() -> None:
    def shared_example(*, value: str, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"type": "string"},
                                    "examples": {
                                        "sample": {"$ref": "#/components/examples/Sample"}
                                    },
                                }
                            },
                        }
                    }
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
                "components": {"examples": {"Sample": {"value": value}}},
            }
        ).encode("utf-8")

    def nested_description(*, keyword: str, description: str, extra: bool) -> bytes:
        nested = {"type": "string", "description": description}
        if keyword == "patternProperties":
            schema: dict[str, object] = {
                "type": "object",
                "patternProperties": {"^x": nested},
            }
        elif keyword == "dependentSchemas":
            schema = {
                "type": "object",
                "properties": {"x": {"type": "string"}},
                "dependentSchemas": {"x": nested},
            }
        elif keyword == "definitions":
            schema = {"type": "object", "definitions": {"X": nested}}
        else:
            schema = {"type": "object", "$defs": {"X": nested}}
        paths: dict[str, object] = {
            "/a": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": schema}},
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        openapi = "3.0.3" if keyword == "definitions" else "3.1.0"
        return json.dumps(
            {"openapi": openapi, "info": {"title": "t", "version": "1"}, "paths": paths}
        ).encode("utf-8")

    evidence = _compare(
        shared_example(value="old", extra=False),
        shared_example(value="new", extra=True),
    )
    assert evidence.classification is CompatibilityClassification.NON_BREAKING
    for keyword in ("$defs", "patternProperties", "dependentSchemas", "definitions"):
        nested = _compare(
            nested_description(keyword=keyword, description="old", extra=False),
            nested_description(keyword=keyword, description="new", extra=True),
        )
        assert nested.classification is CompatibilityClassification.NON_BREAKING


def test_literal_object_keys_named_title_are_never_non_breaking() -> None:
    def extra(paths: dict[str, object], yes: bool) -> dict[str, object]:
        if yes:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return paths

    def pattern_const(*, where: str, key: str, value: str, extra_path: bool) -> bytes:
        schema = {
            "type": "object",
            "patternProperties": {"^x": {"const": {key: value}}},
        }
        if where == "query":
            operation: dict[str, object] = {
                "parameters": [{"name": "q", "in": "query", "schema": schema}],
                "responses": {"200": {"description": "ok"}},
            }
        else:
            operation = {
                "responses": {
                    "200": {
                        "description": "ok",
                        "headers": {"X-Test": {"schema": schema}},
                    }
                }
            }
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": extra({"/a": {"get": operation}}, extra_path),
            }
        ).encode("utf-8")

    def oneof_retarget(*, key: str, value: str, extra_path: bool) -> bytes:
        name = "FilterV1" if value == "a" else "FilterV2"
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "get": {
                                "parameters": [
                                    {
                                        "name": "q",
                                        "in": "query",
                                        "schema": {
                                            "oneOf": [
                                                {
                                                    "$ref": (
                                                        "#/components/schemas/"
                                                        f"{name}"
                                                    )
                                                },
                                                {"type": "boolean"},
                                            ]
                                        },
                                    }
                                ],
                                "responses": {"200": {"description": "ok"}},
                            }
                        }
                    },
                    extra_path,
                ),
                "components": {
                    "schemas": {
                        "FilterV1": {"enum": [{key: "a"}]},
                        "FilterV2": {"enum": [{key: value}]},
                    }
                },
            }
        ).encode("utf-8")

    def callback_literal(
        *, keyword: str, key: str, value: str, extra_path: bool
    ) -> bytes:
        literal: object = [{key: value}] if keyword == "enum" else {key: value}
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "post": {
                                "callbacks": {
                                    "onEvent": {
                                        "{$request.body#/url}": {
                                            "post": {
                                                "requestBody": {
                                                    "content": {
                                                        "application/json": {
                                                            "schema": {
                                                                "type": "object",
                                                                keyword: literal,
                                                            }
                                                        }
                                                    }
                                                },
                                                "responses": {
                                                    "200": {"description": "ok"}
                                                },
                                            }
                                        }
                                    }
                                },
                                "responses": {"200": {"description": "ok"}},
                            }
                        }
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    def link_literal(*, field: str, key: str, value: str, extra_path: bool) -> bytes:
        link: dict[str, object] = {"operationId": "getUser"}
        if field == "parameters":
            link["parameters"] = {"id": {key: value}}
        else:
            link["requestBody"] = {key: value}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/users": {
                            "get": {
                                "responses": {
                                    "200": {
                                        "description": "ok",
                                        "links": {"User": link},
                                    }
                                }
                            }
                        },
                        "/users/{id}": {
                            "get": {
                                "operationId": "getUser",
                                "parameters": [
                                    {
                                        "name": "id",
                                        "in": "path",
                                        "required": True,
                                        "schema": {"type": "string"},
                                    }
                                ],
                                "responses": {"200": {"description": "ok"}},
                            }
                        },
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    for where in ("query", "header"):
        evidence = _compare(
            pattern_const(where=where, key="title", value="a", extra_path=False),
            pattern_const(where=where, key="title", value="b", extra_path=True),
        )
        assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    retarget = _compare(
        oneof_retarget(key="title", value="a", extra_path=False),
        oneof_retarget(key="title", value="b", extra_path=True),
    )
    assert retarget.classification is not CompatibilityClassification.NON_BREAKING
    for keyword in ("const", "enum", "default"):
        evidence = _compare(
            callback_literal(
                keyword=keyword, key="title", value="a", extra_path=False
            ),
            callback_literal(
                keyword=keyword, key="title", value="b", extra_path=True
            ),
        )
        assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    for field in ("parameters", "requestBody"):
        evidence = _compare(
            link_literal(field=field, key="title", value="a", extra_path=False),
            link_literal(field=field, key="title", value="b", extra_path=True),
        )
        assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    for key in ("tags", "x-tenant"):
        evidence = _compare(
            pattern_const(where="query", key=key, value="a", extra_path=False),
            pattern_const(where="query", key=key, value="b", extra_path=True),
        )
        assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_operation_request_body_and_link_description_edits_stay_non_breaking() -> None:
    def extra(paths: dict[str, object], yes: bool) -> dict[str, object]:
        if yes:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return paths

    def body_description(description: str, *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "post": {
                                "requestBody": {
                                    "description": description,
                                    "content": {
                                        "application/json": {
                                            "schema": {"type": "string"}
                                        }
                                    },
                                },
                                "responses": {"200": {"description": "ok"}},
                            }
                        }
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    def link_description(description: str, *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/users": {
                            "get": {
                                "responses": {
                                    "200": {
                                        "description": "ok",
                                        "links": {
                                            "User": {
                                                "operationId": "getUser",
                                                "description": description,
                                            }
                                        },
                                    }
                                }
                            }
                        },
                        "/users/{id}": {
                            "get": {
                                "operationId": "getUser",
                                "parameters": [
                                    {
                                        "name": "id",
                                        "in": "path",
                                        "required": True,
                                        "schema": {"type": "string"},
                                    }
                                ],
                                "responses": {"200": {"description": "ok"}},
                            }
                        },
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    body = _compare(
        body_description("old", extra_path=False),
        body_description("new", extra_path=True),
    )
    link = _compare(
        link_description("old", extra_path=False),
        link_description("new", extra_path=True),
    )
    assert body.classification is CompatibilityClassification.NON_BREAKING
    assert link.classification is CompatibilityClassification.NON_BREAKING


def test_boolean_and_number_literals_are_never_non_breaking() -> None:
    def extra(paths: dict[str, object], yes: bool) -> dict[str, object]:
        if yes:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return paths

    def query_schema(schema: dict[str, object], *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "get": {
                                "parameters": [
                                    {"name": "q", "in": "query", "schema": schema}
                                ],
                                "responses": {"200": {"description": "ok"}},
                            }
                        }
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    def header_const(value: object, *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "get": {
                                "responses": {
                                    "200": {
                                        "description": "ok",
                                        "headers": {
                                            "X-Test": {"schema": {"const": value}}
                                        },
                                    }
                                }
                            }
                        }
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    def encoding_header_const(value: object, *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/a": {
                            "post": {
                                "requestBody": {
                                    "content": {
                                        "multipart/form-data": {
                                            "schema": {
                                                "type": "object",
                                                "properties": {
                                                    "f": {"type": "string"}
                                                },
                                            },
                                            "encoding": {
                                                "f": {
                                                    "headers": {
                                                        "X-Test": {
                                                            "schema": {
                                                                "const": value
                                                            }
                                                        }
                                                    }
                                                }
                                            },
                                        }
                                    }
                                },
                                "responses": {"200": {"description": "ok"}},
                            }
                        }
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    def link_param(value: object, *, extra_path: bool) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": extra(
                    {
                        "/users": {
                            "get": {
                                "responses": {
                                    "200": {
                                        "description": "ok",
                                        "links": {
                                            "User": {
                                                "operationId": "getUser",
                                                "parameters": {"id": value},
                                            }
                                        },
                                    }
                                }
                            }
                        },
                        "/users/{id}": {
                            "get": {
                                "operationId": "getUser",
                                "parameters": [
                                    {
                                        "name": "id",
                                        "in": "path",
                                        "required": True,
                                        "schema": {"type": "string"},
                                    }
                                ],
                                "responses": {"200": {"description": "ok"}},
                            }
                        },
                    },
                    extra_path,
                ),
            }
        ).encode("utf-8")

    cases = (
        (query_schema({"const": 1}, extra_path=False), query_schema({"const": True}, extra_path=True)),
        (query_schema({"const": 0}, extra_path=False), query_schema({"const": False}, extra_path=True)),
        (
            query_schema({"type": "array", "items": {"default": 1}}, extra_path=False),
            query_schema({"type": "array", "items": {"default": True}}, extra_path=True),
        ),
        (
            query_schema(
                {"type": "object", "patternProperties": {"^x": {"const": 1}}},
                extra_path=False,
            ),
            query_schema(
                {"type": "object", "patternProperties": {"^x": {"const": True}}},
                extra_path=True,
            ),
        ),
        (header_const(1, extra_path=False), header_const(True, extra_path=True)),
        (
            encoding_header_const(1, extra_path=False),
            encoding_header_const(True, extra_path=True),
        ),
        (link_param(1, extra_path=False), link_param(True, extra_path=True)),
    )
    for baseline, candidate in cases:
        evidence = _compare(baseline, candidate)
        assert evidence.classification is not CompatibilityClassification.NON_BREAKING

    same_number = _compare(
        query_schema({"const": 1}, extra_path=False),
        query_schema({"const": 1.0}, extra_path=True),
    )
    assert same_number.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_image_reports_removed_path_as_breaking() -> None:
    baseline = make_spec(
        make_document(
            _openapi({"/items": {"get": {"responses": {"200": {"description": "ok"}}}}})
        )
    )
    candidate = make_spec(make_document(_openapi({})))
    evidence = OasdiffContractChangeSource(
        OfflineOasdiffRunner(), timeout_seconds=30
    ).compare(baseline=baseline, candidate=candidate)
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.engine_name == "oasdiff"
    assert evidence.engine_version == "1.44.0"
    assert any(item.classification is CompatibilityClassification.BREAKING for item in evidence.changes)


def test_runner_argv_enforces_network_none_and_pull_never() -> None:
    argv = build_docker_argv(stage_dir=Path("/tmp/stage"), name="probe")
    assert "--network=none" in argv
    assert "--pull=never" in argv
    assert "--open" not in argv
    assert IMAGE_REF in argv
    assert any(part.startswith("@sha256:") or "@sha256:" in part for part in (IMAGE_REF,))


def test_container_cannot_read_host_path_outside_staged_volume(tmp_path: Path) -> None:
    """Probe filesystem confinement using production docker flags."""
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "probe.txt").write_text("visible", encoding="utf-8")
    secret = tmp_path / "host-secret.txt"
    secret.write_text("secret", encoding="utf-8")
    flags = _production_flags(stage, name="kernector-oasdiff-confine")
    assert "--network=none" in flags
    assert "--pull=never" in flags
    assert "--read-only" in flags
    completed = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *flags,
            "--entrypoint",
            "sh",
            IMAGE_REF,
            "-c",
            f"test -r /fixtures/probe.txt && test ! -r {secret.as_posix()!r}",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr



def test_container_network_mode_is_none() -> None:
    name = "kernector-oasdiff-netprobe"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    try:
        start = subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                name,
                "--pull=never",
                "--network=none",
                "--entrypoint",
                "sleep",
                IMAGE_REF,
                "30",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if start.returncode != 0:
            if os.environ.get("OASDIFF_INTEGRATION") == "1":
                pytest.fail(f"could not start probe container: {start.stderr}")
            pytest.skip(f"could not start probe container: {start.stderr}")
        inspect = subprocess.run(
            ["docker", "inspect", "-f", "{{.HostConfig.NetworkMode}}", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        assert inspect.returncode == 0
        assert inspect.stdout.strip() == "none"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def _marked_query(level: str, schema_type: str) -> dict:
    return {
        "get": {
            "x-stability-level": level,
            "parameters": [
                {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": schema_type},
                }
            ],
            "responses": {"200": {"description": "ok"}},
        }
    }


def test_pinned_engine_does_not_hide_breaking_removal_when_marked_draft() -> None:
    marked = {"get": {"x-stability-level": "draft", "responses": {"200": {"description": "ok"}}}}
    baseline = _openapi({"/items": marked, "/keep": marked})
    candidate = _openapi(
        {"/keep": marked, "/next": {"get": {"responses": {"200": {"description": "ok"}}}}}
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_does_not_hide_breaking_removal_when_marked_alpha() -> None:
    marked = {"get": {"x-stability-level": "alpha", "responses": {"200": {"description": "ok"}}}}
    baseline = _openapi({"/items": marked, "/keep": marked})
    candidate = _openapi(
        {"/keep": marked, "/next": {"get": {"responses": {"200": {"description": "ok"}}}}}
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_does_not_hide_breaking_type_change_when_marked_draft() -> None:
    baseline = _openapi({"/items": _marked_query("draft", "string")})
    candidate = _openapi(
        {
            "/items": _marked_query("draft", "integer"),
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_does_not_hide_breaking_type_change_when_marked_alpha() -> None:
    baseline = _openapi({"/items": _marked_query("alpha", "string")})
    candidate = _openapi(
        {
            "/items": _marked_query("alpha", "integer"),
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_does_not_hide_removal_after_sunset() -> None:
    deprecated = {
        "delete": {
            "deprecated": True,
            "x-sunset": "2020-01-01",
            "responses": {"200": {"description": "ok"}},
        }
    }
    baseline = _openapi({"/items": deprecated})
    candidate = _openapi({"/next": {"get": {"responses": {"200": {"description": "ok"}}}}})
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_path_parameter_rename_still_reports_explode_change() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "q",
                            "in": "query",
                            "style": "form",
                            "explode": True,
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "q",
                            "in": "query",
                            "style": "form",
                            "explode": False,
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_path_parameter_rename_alone_stays_non_breaking() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_parameter_moved_to_path_still_reports_explode_change() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "style": "form",
                            "explode": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{id}": {
                "parameters": [
                    {
                        "name": "q",
                        "in": "query",
                        "style": "form",
                        "explode": False,
                        "schema": {"type": "string"},
                    }
                ],
                "get": {"responses": {"200": {"description": "ok"}}},
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_response_header_case_change_still_detects_enum_change() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "X-S": {"schema": {"type": "string", "enum": ["a"]}}
                            },
                        }
                    }
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "x-s": {"schema": {"type": "string", "enum": ["a", "b"]}}
                            },
                        }
                    }
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_path_rename_still_detects_response_header_enum_change() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "X-S": {"schema": {"type": "string", "enum": ["a"]}}
                            },
                        }
                    },
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "X-S": {"schema": {"type": "string", "enum": ["a", "b"]}}
                            },
                        }
                    },
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_media_charset_change_still_reports_encoding_change() -> None:
    baseline = _openapi(
        {
            "/upload": {
                "post": {
                    "requestBody": {
                        "content": {
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"file": {"type": "string"}},
                                },
                                "encoding": {"file": {"contentType": "image/png"}},
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/upload": {
                "post": {
                    "requestBody": {
                        "content": {
                            "multipart/form-data; charset=utf-8": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"file": {"type": "string"}},
                                },
                                "encoding": {"file": {"contentType": "image/jpeg"}},
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def _body_property_spec(
    openapi: str,
    *,
    request_schema: dict | None = None,
    response_schema: dict | None = None,
    dialect: str | None = None,
    extra_path: bool = False,
) -> bytes:
    operation: dict = {"responses": {"200": {"description": "ok"}}}
    if request_schema is not None:
        operation["requestBody"] = {
            "content": {"application/json": {"schema": request_schema}}
        }
    if response_schema is not None:
        operation["responses"]["200"]["content"] = {
            "application/json": {"schema": response_schema}
        }
    paths = {"/items": {"post" if request_schema is not None else "get": operation}}
    if extra_path:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    document: dict = {
        "openapi": openapi,
        "info": {"title": "t", "version": "1"},
        "paths": paths,
    }
    if dialect is not None:
        document["jsonSchemaDialect"] = dialect
    return json.dumps(document).encode("utf-8")


def test_pinned_engine_openapi_30_to_31_request_nullable_kept_is_not_non_breaking() -> None:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string", "nullable": True}},
    }
    evidence = _compare(
        _body_property_spec("3.0.3", request_schema=schema),
        _body_property_spec("3.1.0", request_schema=schema, extra_path=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_openapi_31_to_30_response_nullable_kept_is_not_non_breaking() -> None:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string", "nullable": True}},
    }
    evidence = _compare(
        _body_property_spec("3.1.0", response_schema=schema),
        _body_property_spec("3.0.3", response_schema=schema, extra_path=True),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_openapi_30_to_31_exclusive_minimum_rewrite_is_not_non_breaking() -> None:
    baseline = _body_property_spec(
        "3.0.3",
        request_schema={
            "type": "object",
            "properties": {
                "n": {"type": "number", "minimum": 1, "exclusiveMinimum": True}
            },
        },
    )
    candidate = _body_property_spec(
        "3.1.0",
        request_schema={
            "type": "object",
            "properties": {"n": {"type": "number", "exclusiveMinimum": 5}},
        },
        extra_path=True,
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_openapi_30_to_31_ref_sibling_max_length_is_not_non_breaking() -> None:
    def spec(version: str, *, extra_path: bool) -> bytes:
        document = {
            "openapi": version,
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {
                                    "$ref": "#/components/schemas/Code",
                                    "maxLength": 3,
                                },
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
            "components": {"schemas": {"Code": {"type": "string"}}},
        }
        if extra_path:
            document["paths"]["/next"] = {
                "get": {"responses": {"200": {"description": "ok"}}}
            }
        return json.dumps(document).encode("utf-8")

    evidence = _compare(spec("3.0.3", extra_path=False), spec("3.1.0", extra_path=True))
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_pinned_engine_json_schema_dialect_change_is_not_non_breaking() -> None:
    schema = {"type": "object", "properties": {"id": {"type": "string"}}}
    evidence = _compare(
        _body_property_spec(
            "3.1.0",
            response_schema=schema,
            dialect="https://json-schema.org/draft/2020-12/schema",
        ),
        _body_property_spec(
            "3.1.0",
            response_schema=schema,
            dialect="http://json-schema.org/draft-04/schema#",
            extra_path=True,
        ),
    )
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING


def _not_non_breaking(evidence) -> None:
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
    assert evidence.classification in {
        CompatibilityClassification.BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


def test_pinned_engine_stability_downgrade_without_prior_level_is_not_non_breaking() -> None:
    baseline = _openapi({"/items": {"get": {"responses": {"200": {"description": "ok"}}}}})
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "x-stability-level": "alpha",
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_stability_downgrade_stable_to_beta_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "x-stability-level": "stable",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "x-stability-level": "beta",
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_required_header_named_stability_level_removal_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "x-stability-level": {
                                    "required": True,
                                    "schema": {"type": "string"},
                                }
                            },
                        }
                    }
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {"200": {"description": "ok", "headers": {}}}
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_query_parameter_removed_after_sunset_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "deprecated": True,
                            "x-sunset": "2020-01-01",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {"parameters": [], "responses": {"200": {"description": "ok"}}}
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_request_property_removed_after_sunset_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "name": {
                                            "type": "string",
                                            "deprecated": True,
                                            "x-sunset": "2020-01-01",
                                        },
                                        "id": {"type": "string"},
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"id": {"type": "string"}},
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_required_response_property_removed_after_sunset_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["name", "id"],
                                        "properties": {
                                            "name": {
                                                "type": "string",
                                                "deprecated": True,
                                                "x-sunset": "2020-01-01",
                                            },
                                            "id": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["id"],
                                        "properties": {"id": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    }
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_path_item_ref_removal_after_sunset_is_not_non_breaking() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/items": {"$ref": "#/components/pathItems/Item"}},
            "components": {
                "pathItems": {
                    "Item": {
                        "delete": {
                            "deprecated": True,
                            "x-sunset": "2020-01-01",
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/next": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "components": {
                "pathItems": {
                    "Item": {
                        "delete": {
                            "deprecated": True,
                            "x-sunset": "2020-01-01",
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_renamed_path_parameter_multiple_of_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer", "multipleOf": 2},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer", "multipleOf": 4},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_renamed_path_parameter_matrix_style_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "style": "matrix",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_header_parameter_case_rename_still_reports_explode() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "X-Ids",
                            "in": "header",
                            "explode": False,
                            "schema": {"type": "array", "items": {"type": "string"}},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "x-ids",
                            "in": "header",
                            "explode": True,
                            "schema": {"type": "array", "items": {"type": "string"}},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_renamed_request_media_type_still_compares_root_pattern() -> None:
    baseline = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": {"type": "string"}}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/vnd.x+json": {
                                "schema": {"type": "string", "pattern": "^a"}
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_request_media_type_version_parameter_change_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json;version=1": {"schema": {"type": "string"}}
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json;version=2": {"schema": {"type": "string"}}
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_path_parameter_rename_alone_stays_non_breaking() -> None:
    baseline = _openapi(
        {
            "/users/{id}": {
                "get": {
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/users/{userId}": {
                "get": {
                    "parameters": [
                        {
                            "name": "userId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_versioned_media_types_stay_non_breaking_when_unchanged() -> None:
    paths = {
        "/items": {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json;version=1": {"schema": {"type": "string"}},
                        "application/json;version=2": {"schema": {"type": "string"}},
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
    }
    candidate_paths = dict(paths)
    candidate_paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    evidence = _compare(_openapi(paths), _openapi(candidate_paths))
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_versioned_media_type_pattern_change_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json;version=1": {"schema": {"type": "string"}},
                            "application/json;version=2": {"schema": {"type": "string"}},
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json;version=1": {
                                "schema": {"type": "string", "pattern": "^a"}
                            },
                            "application/json;version=2": {"schema": {"type": "string"}},
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_openapi_patch_bump_stays_non_breaking() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.2",
            "info": {"title": "t", "version": "1"},
            "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
        }
    ).encode("utf-8")
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_openapi_31_patch_bump_stays_non_breaking() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.1.1",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
        }
    ).encode("utf-8")
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def _sunset_query() -> dict:
    return {
        "name": "q",
        "in": "query",
        "deprecated": True,
        "x-sunset": "2020-01-01",
        "schema": {"type": "string"},
    }


def test_pinned_engine_shared_sunset_parameter_removed_from_one_path_is_not_breaking() -> None:
    shared = {"$ref": "#/components/parameters/Q"}
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "parameters": [shared],
                        "responses": {"200": {"description": "ok"}},
                    }
                },
                "/b": {
                    "get": {
                        "parameters": [shared],
                        "responses": {"200": {"description": "ok"}},
                    }
                },
            },
            "components": {"parameters": {"Q": _sunset_query()}},
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {"get": {"parameters": [], "responses": {"200": {"description": "ok"}}}},
                "/b": {
                    "get": {
                        "parameters": [shared],
                        "responses": {"200": {"description": "ok"}},
                    }
                },
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
            "components": {"parameters": {"Q": _sunset_query()}},
        }
    ).encode("utf-8")
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.BREAKING
    assert "request-parameter-sunset-date-too-small" not in {
        item.change_id for item in evidence.changes
    }


def test_pinned_engine_sunset_parameter_moved_to_operation_stays_non_breaking() -> None:
    param = _sunset_query()
    baseline = _openapi(
        {
            "/a": {
                "parameters": [param],
                "get": {"responses": {"200": {"description": "ok"}}},
            }
        }
    )
    candidate = _openapi(
        {
            "/a": {
                "get": {
                    "parameters": [param],
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_shared_sunset_property_removed_from_one_path_is_not_breaking() -> None:
    address = {
        "type": "object",
        "properties": {
            "fax": {
                "type": "string",
                "deprecated": True,
                "x-sunset": "2020-01-01",
            },
            "city": {"type": "string"},
        },
    }
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "#/components/schemas/Address"}
                                    }
                                },
                            }
                        }
                    }
                },
                "/b": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "#/components/schemas/Address"}
                                    }
                                },
                            }
                        }
                    }
                },
            },
            "components": {"schemas": {"Address": address}},
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {"city": {"type": "string"}},
                                        }
                                    }
                                },
                            }
                        }
                    }
                },
                "/b": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "#/components/schemas/Address"}
                                    }
                                },
                            }
                        }
                    }
                },
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
            "components": {"schemas": {"Address": address}},
        }
    ).encode("utf-8")
    evidence = _compare(baseline, candidate)
    assert evidence.classification is not CompatibilityClassification.BREAKING
    assert "response-property-sunset-date-too-small" not in {
        item.change_id for item in evidence.changes
    }


def test_pinned_engine_alpha_operation_invalid_stability_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "x-stability-level": "alpha",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "x-stability-level": "nope",
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_shared_schema_repoint_after_sunset_is_not_non_breaking() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {
                                                "billing": {
                                                    "$ref": "#/components/schemas/Address"
                                                },
                                                "shipping": {
                                                    "$ref": "#/components/schemas/Address"
                                                },
                                            },
                                        }
                                    }
                                },
                            }
                        }
                    }
                }
            },
            "components": {
                "schemas": {
                    "Address": {
                        "type": "object",
                        "required": ["fax"],
                        "properties": {
                            "fax": {
                                "type": "string",
                                "deprecated": True,
                                "x-sunset": "2020-01-01",
                            }
                        },
                    },
                    "NoFax": {"type": "object", "properties": {}},
                }
            },
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {
                                                "billing": {
                                                    "$ref": "#/components/schemas/Address"
                                                },
                                                "shipping": {
                                                    "$ref": "#/components/schemas/NoFax"
                                                },
                                            },
                                        }
                                    }
                                },
                            }
                        }
                    }
                },
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
            "components": {
                "schemas": {
                    "Address": {
                        "type": "object",
                        "required": ["fax"],
                        "properties": {
                            "fax": {
                                "type": "string",
                                "deprecated": True,
                                "x-sunset": "2020-01-01",
                            }
                        },
                    },
                    "NoFax": {"type": "object", "properties": {}},
                }
            },
        }
    ).encode("utf-8")
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_additional_properties_removal_after_sunset_is_not_non_breaking() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "additionalProperties": {
                                            "type": "object",
                                            "required": ["fax"],
                                            "properties": {
                                                "fax": {
                                                    "type": "string",
                                                    "deprecated": True,
                                                    "x-sunset": "2020-01-01",
                                                }
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "additionalProperties": {
                                            "type": "object",
                                            "properties": {},
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            },
            "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
        }
    )
    _not_non_breaking(_compare(baseline, candidate))


def test_pinned_engine_default_json_schema_dialect_stays_non_breaking() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.1.0",
            "jsonSchemaDialect": "https://spec.openapis.org/oas/3.1/dialect/base",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/next": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
        }
    ).encode("utf-8")
    evidence = _compare(baseline, candidate)
    assert evidence.classification is CompatibilityClassification.NON_BREAKING


def _change_ids(evidence) -> list[str]:
    return [item.change_id for item in evidence.changes]


def test_pinned_engine_expired_sunset_extension_does_not_invent_deprecation() -> None:
    baseline = _openapi(
        {
            "/items": {
                "delete": {
                    "deprecated": True,
                    "x-sunset": "2020-01-01",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "delete": {
                    "deprecated": True,
                    "x-sunset": "2099-01-01",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    evidence = _compare(baseline, candidate)
    assert "endpoint-deprecated-with-sunset" not in _change_ids(evidence)
    assert "endpoint-deprecated" not in _change_ids(evidence)


def test_pinned_engine_beta_deprecation_is_recorded_once() -> None:
    baseline = _openapi(
        {
            "/items": {
                "delete": {
                    "x-stability-level": "beta",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "delete": {
                    "x-stability-level": "beta",
                    "deprecated": True,
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    evidence = _compare(baseline, candidate)
    assert _change_ids(evidence).count("endpoint-deprecated") == 1


def test_pinned_engine_alpha_deprecation_is_kept_from_lifecycle_run() -> None:
    baseline = _openapi(
        {
            "/items": {
                "delete": {
                    "x-stability-level": "alpha",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "delete": {
                    "x-stability-level": "alpha",
                    "deprecated": True,
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    evidence = _compare(baseline, candidate)
    assert "endpoint-deprecated" in _change_ids(evidence)


def test_pinned_engine_parameter_sunset_extension_does_not_invent_deprecation() -> None:
    baseline = _openapi(
        {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "deprecated": True,
                            "x-sunset": "2020-01-01",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    candidate = _openapi(
        {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "deprecated": True,
                            "x-sunset": "2099-01-01",
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    evidence = _compare(baseline, candidate)
    assert "request-parameter-deprecated" not in _change_ids(evidence)


def test_pinned_engine_property_sunset_extension_does_not_invent_deprecation() -> None:
    def _spec(sunset: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/items": {
                        "get": {
                            "responses": {
                                "200": {
                                    "description": "ok",
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "properties": {
                                                    "fax": {
                                                        "type": "string",
                                                        "deprecated": True,
                                                        "x-sunset": sunset,
                                                    }
                                                },
                                            }
                                        }
                                    },
                                }
                            }
                        }
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(_spec("2020-01-01"), _spec("2099-01-01"))
    assert "response-property-deprecated-with-sunset" not in _change_ids(evidence)
    assert "response-property-deprecated" not in _change_ids(evidence)


def test_pinned_engine_request_property_sunset_extension_does_not_invent_deprecation() -> None:
    def _spec(sunset: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/items": {
                        "post": {
                            "requestBody": {
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {
                                                "fax": {
                                                    "type": "string",
                                                    "deprecated": True,
                                                    "x-sunset": sunset,
                                                }
                                            },
                                        }
                                    }
                                }
                            },
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(_spec("2020-01-01"), _spec("2099-01-01"))
    assert "request-property-deprecated-with-sunset" not in _change_ids(evidence)
    assert "request-property-deprecated" not in _change_ids(evidence)


def test_pinned_engine_truncated_alpha_type_changes_keep_breaking_findings() -> None:
    def _bulk(schema_type: str) -> bytes:
        paths = {}
        for index in range(400):
            paths[f"/p{index}"] = {
                "get": {
                    "x-stability-level": "alpha",
                    "parameters": [
                        {
                            "name": f"q{param}",
                            "in": "query",
                            "schema": {"type": schema_type},
                        }
                        for param in range(10)
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    evidence = OasdiffContractChangeSource(
        OfflineOasdiffRunner(), timeout_seconds=60
    ).compare(
        baseline=make_spec(make_document(_bulk("string"))),
        candidate=make_spec(make_document(_bulk("integer"))),
    )
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.completeness is Completeness.INCOMPLETE
    assert any(
        item.classification is CompatibilityClassification.BREAKING
        for item in evidence.changes
    )


def _with_added_endpoint(paths: dict) -> dict:
    updated = dict(paths)
    updated["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return updated


def test_pinned_engine_undeclared_required_change_is_not_non_breaking() -> None:
    def _post(schema: dict, *, added: bool) -> bytes:
        paths = {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": schema}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        return _openapi(_with_added_endpoint(paths) if added else paths)

    any_of = {
        "anyOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name"]},
        ]
    }
    any_of_changed = {
        "anyOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name", "email"]},
        ]
    }
    _not_non_breaking(
        _compare(_post(any_of, added=False), _post(any_of_changed, added=True))
    )
    mapped = {"type": "object", "additionalProperties": {"type": "string"}}
    mapped_required = {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "required": ["email"],
    }
    _not_non_breaking(
        _compare(_post(mapped, added=False), _post(mapped_required, added=True))
    )


def test_pinned_engine_parameter_content_media_type_rename_is_not_non_breaking() -> None:
    def _param(media: str, *, added: bool) -> bytes:
        paths = {
            "/items": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "content": {media: {"schema": {"type": "object"}}},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        return _openapi(_with_added_endpoint(paths) if added else paths)

    _not_non_breaking(
        _compare(
            _param("application/json", added=False),
            _param("application/xml", added=True),
        )
    )


def test_pinned_engine_nested_sunset_extension_does_not_invent_deprecation() -> None:
    def _spec(sunset: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/items": {
                        "get": {
                            "responses": {
                                "200": {
                                    "description": "ok",
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "$ref": "#/components/schemas/Item"
                                            }
                                        }
                                    },
                                }
                            }
                        }
                    }
                },
                "components": {
                    "schemas": {
                        "Item": {
                            "type": "object",
                            "properties": {
                                "wrap": {
                                    "type": "object",
                                    "properties": {
                                        "fax": {
                                            "type": "string",
                                            "deprecated": True,
                                            "x-sunset": sunset,
                                        }
                                    },
                                }
                            },
                        }
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(_spec("2020-01-01"), _spec("2099-01-01"))
    assert "response-property-deprecated-with-sunset" not in _change_ids(evidence)
    assert "response-property-deprecated" not in _change_ids(evidence)


def test_pinned_engine_webhook_sunset_extension_does_not_invent_deprecation() -> None:
    def _spec(sunset: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/keep": {"get": {"responses": {"200": {"description": "ok"}}}}
                },
                "webhooks": {
                    "item": {
                        "post": {
                            "deprecated": True,
                            "x-sunset": sunset,
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(_spec("2020-01-01"), _spec("2099-01-01"))
    assert "endpoint-deprecated-with-sunset" not in _change_ids(evidence)
    assert "endpoint-deprecated" not in _change_ids(evidence)


def test_pinned_engine_alpha_nested_property_deprecation_is_kept() -> None:
    def _spec(*, deprecated: bool) -> bytes:
        fax: dict[str, object] = {"type": "string"}
        if deprecated:
            fax["deprecated"] = True
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/items": {
                        "get": {
                            "x-stability-level": "alpha",
                            "responses": {
                                "200": {
                                    "description": "ok",
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "properties": {
                                                    "wrap": {
                                                        "type": "object",
                                                        "properties": {"fax": fax},
                                                    }
                                                },
                                            }
                                        }
                                    },
                                }
                            },
                        }
                    }
                },
            }
        ).encode("utf-8")

    evidence = _compare(_spec(deprecated=False), _spec(deprecated=True))
    assert "response-property-deprecated" in _change_ids(evidence)


def test_pinned_engine_shared_required_schema_undeclared_use_is_not_non_breaking() -> None:
    def _docs(*, candidate: bool, added: bool) -> bytes:
        needs = {
            "type": "object",
            "required": ["name", "email"] if candidate else ["name"],
        }
        schema = {
            "type": "object",
            "properties": {
                "account": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Account"},
                        {"$ref": "#/components/schemas/Needs"},
                    ]
                },
                "contact": {
                    "anyOf": [
                        {"$ref": "#/components/schemas/Needs"},
                        {"type": "object", "required": ["phone"]},
                    ]
                },
            },
        }
        paths = {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": schema}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        document = {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": _with_added_endpoint(paths) if added else paths,
            "components": {
                "schemas": {
                    "Account": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "email": {"type": "string"},
                        },
                        "required": ["name", "email"],
                    },
                    "Needs": needs,
                }
            },
        }
        return json.dumps(document).encode("utf-8")

    _not_non_breaking(
        _compare(_docs(candidate=False, added=False), _docs(candidate=True, added=True))
    )


def _webhook_openapi(webhooks: dict, *, extra: bool = False, components: dict | None = None) -> bytes:
    paths = {"/keep": {"get": {"responses": {"200": {"description": "ok"}}}}}
    if extra:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    document: dict[str, object] = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": paths,
        "webhooks": webhooks,
    }
    if components is not None:
        document["components"] = components
    return json.dumps(document).encode("utf-8")


def test_pinned_engine_webhook_breaking_schema_gaps_are_not_non_breaking() -> None:
    mapped = {"type": "object", "additionalProperties": {"type": "string"}}
    mapped_required = {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "required": ["email"],
    }
    any_of = {
        "anyOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name"]},
        ]
    }
    any_of_changed = {
        "anyOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name", "email"]},
        ]
    }

    def body(schema: dict) -> dict:
        return {
            "item": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": schema}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }

    def param(target: str) -> dict:
        return {
            "item": {
                "post": {
                    "parameters": [
                        {
                            "name": "X-Mode",
                            "in": "header",
                            "schema": {
                                "oneOf": [{"$ref": f"#/components/schemas/{target}"}]
                            },
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }

    components = {
        "schemas": {
            "V1": {"type": "string", "enum": ["a"]},
            "V2": {"type": "string", "enum": ["a", "b"]},
        }
    }
    _not_non_breaking(
        _compare(
            _webhook_openapi(body(mapped_required)),
            _webhook_openapi(body(mapped), extra=True),
        )
    )
    _not_non_breaking(
        _compare(
            _webhook_openapi(body(any_of)),
            _webhook_openapi(body(any_of_changed), extra=True),
        )
    )
    _not_non_breaking(
        _compare(
            _webhook_openapi(param("V1"), components=components),
            _webhook_openapi(param("V2"), extra=True, components=components),
        )
    )


def _pet_discriminator_openapi(*, mapping: bool, bark_type: str = "string", extra: bool = False) -> bytes:
    pet: dict[str, object] = {
        "type": "object",
        "properties": {
            "petType": {"type": "string"},
            "name": {"type": "string"},
        },
        "discriminator": {"propertyName": "petType"},
    }
    if mapping:
        pet["discriminator"] = {
            "propertyName": "petType",
            "mapping": {"dog": "#/components/schemas/Dog"},
        }
    paths: dict[str, object] = {
        "/pets": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/Pet"},
                                }
                            }
                        },
                    }
                }
            }
        }
    }
    if extra:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {
                "schemas": {
                    "Pet": pet,
                    "Dog": {
                        "allOf": [
                            {"$ref": "#/components/schemas/Pet"},
                            {
                                "type": "object",
                                "properties": {"bark": {"type": bark_type}},
                            },
                        ]
                    },
                }
            },
        }
    ).encode("utf-8")


def test_pinned_engine_discriminator_subtype_change_is_not_non_breaking() -> None:
    for mapping in (True, False):
        _not_non_breaking(
            _compare(
                _pet_discriminator_openapi(mapping=mapping),
                _pet_discriminator_openapi(
                    mapping=mapping, bark_type="integer", extra=True
                ),
            )
        )
    control = _compare(
        _pet_discriminator_openapi(mapping=True),
        json.dumps(
            {
                **json.loads(_pet_discriminator_openapi(mapping=True, extra=True)),
                "components": {
                    "schemas": {
                        **json.loads(_pet_discriminator_openapi(mapping=True))[
                            "components"
                        ]["schemas"],
                        "Pet": {
                            **json.loads(_pet_discriminator_openapi(mapping=True))[
                                "components"
                            ]["schemas"]["Pet"],
                            "properties": {
                                "petType": {"type": "string"},
                                "name": {"type": "integer"},
                            },
                        },
                    }
                },
            }
        ).encode("utf-8"),
    )
    assert control.classification is CompatibilityClassification.BREAKING
    nested = json.loads(_pet_discriminator_openapi(mapping=True))
    nested["components"]["schemas"]["Dog"]["discriminator"] = {"propertyName": "breed"}
    nested_after = json.loads(
        _pet_discriminator_openapi(mapping=True, bark_type="integer", extra=True)
    )
    nested_after["components"]["schemas"]["Dog"]["discriminator"] = {
        "propertyName": "breed"
    }
    _not_non_breaking(
        _compare(json.dumps(nested).encode("utf-8"), json.dumps(nested_after).encode("utf-8"))
    )
    parent_allof = json.loads(_pet_discriminator_openapi(mapping=False))
    parent_allof["components"]["schemas"]["Pet"] = {
        "allOf": [
            {
                "type": "object",
                "properties": {
                    "petType": {"type": "string"},
                    "name": {"type": "string"},
                },
            },
            {"discriminator": {"propertyName": "petType"}},
        ]
    }
    parent_allof_after = json.loads(
        _pet_discriminator_openapi(mapping=False, bark_type="integer", extra=True)
    )
    parent_allof_after["components"]["schemas"]["Pet"] = parent_allof["components"][
        "schemas"
    ]["Pet"]
    _not_non_breaking(
        _compare(
            json.dumps(parent_allof).encode("utf-8"),
            json.dumps(parent_allof_after).encode("utf-8"),
        )
    )
    plain = json.loads(_pet_discriminator_openapi(mapping=True))
    plain["components"]["schemas"]["Pet"]["discriminator"]["mapping"] = {"dog": "Dog"}
    plain["components"]["schemas"]["Dog"] = {
        "type": "object",
        "properties": {"bark": {"type": "string"}},
    }
    plain_after = json.loads(json.dumps(plain))
    plain_after["paths"]["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    plain_after["components"]["schemas"]["Dog"]["properties"]["bark"]["type"] = "integer"
    _not_non_breaking(
        _compare(json.dumps(plain).encode("utf-8"), json.dumps(plain_after).encode("utf-8"))
    )
    inline = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/pets": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"petType": {"type": "string"}},
                                        "discriminator": {
                                            "propertyName": "petType",
                                            "mapping": {
                                                "dog": "#/components/schemas/Dog"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "Dog": {
                    "type": "object",
                    "properties": {"bark": {"type": "string"}},
                }
            }
        },
    }
    inline_after = json.loads(json.dumps(inline))
    inline_after["paths"]["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    inline_after["components"]["schemas"]["Dog"]["properties"]["bark"]["type"] = "integer"
    _not_non_breaking(
        _compare(json.dumps(inline).encode("utf-8"), json.dumps(inline_after).encode("utf-8"))
    )
    inline_property = json.loads(json.dumps(inline))
    inline_property["paths"]["/pets"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"] = {
        "type": "object",
        "properties": {
            "pet": inline["paths"]["/pets"]["get"]["responses"]["200"]["content"][
                "application/json"
            ]["schema"]
        },
    }
    inline_property_after = json.loads(json.dumps(inline_property))
    inline_property_after["paths"]["/next"] = {
        "get": {"responses": {"200": {"description": "ok"}}}
    }
    inline_property_after["components"]["schemas"]["Dog"]["properties"]["bark"][
        "type"
    ] = "integer"
    _not_non_breaking(
        _compare(
            json.dumps(inline_property).encode("utf-8"),
            json.dumps(inline_property_after).encode("utf-8"),
        )
    )


def _safe_discriminator_openapi(
    *,
    extra: bool = False,
    optional_pet: bool = False,
    optional_dog: bool = False,
    request: bool = False,
    oneof: bool = False,
    add_cat: bool = False,
    dog_extension: bool = False,
    shared_collar: bool = False,
    optional_collar: bool = False,
    request_dog: bool = False,
    bark_type: str = "string",
    subtypes: int = 0,
) -> bytes:
    if oneof:
        schemas: dict[str, object] = {
            "Pet": {
                "oneOf": [
                    {"$ref": "#/components/schemas/Dog"},
                    {"$ref": "#/components/schemas/Cat"},
                ],
                "discriminator": {
                    "propertyName": "petType",
                    "mapping": {
                        "dog": "#/components/schemas/Dog",
                        "cat": "#/components/schemas/Cat",
                    },
                },
            },
            "Dog": {
                "type": "object",
                "properties": {
                    "petType": {"type": "string"},
                    "bark": {"type": bark_type},
                    **({"nick": {"type": "string"}} if optional_dog else {}),
                },
            },
            "Cat": {
                "type": "object",
                "properties": {"petType": {"type": "string"}, "meow": {"type": "string"}},
            },
        }
    else:
        pet_properties = {"petType": {"type": "string"}, "name": {"type": "string"}}
        if optional_pet:
            pet_properties["nick"] = {"type": "string"}
        dog: dict[str, object] = {
            "allOf": [
                {"$ref": "#/components/schemas/Pet"},
                {
                    "type": "object",
                    "properties": {
                        "bark": {"type": bark_type},
                        **(
                            {"collar": {"$ref": "#/components/schemas/Collar"}}
                            if shared_collar
                            else {}
                        ),
                    },
                },
            ]
        }
        if dog_extension:
            dog["x-note"] = "n"
        schemas = {
            "Pet": {
                "type": "object",
                "properties": pet_properties,
                "discriminator": {"propertyName": "petType"},
            },
            "Dog": dog,
        }
        if add_cat:
            schemas["Cat"] = {
                "allOf": [
                    {"$ref": "#/components/schemas/Pet"},
                    {"type": "object", "properties": {"meow": {"type": "string"}}},
                ]
            }
        if shared_collar:
            collar_properties = {"size": {"type": "string"}}
            if optional_collar:
                collar_properties["color"] = {"type": "string"}
            schemas["Collar"] = {"type": "object", "properties": collar_properties}
        for index in range(subtypes):
            schemas[f"S{index}"] = {
                "allOf": [
                    {"$ref": "#/components/schemas/Pet"},
                    {
                        "type": "object",
                        "properties": {f"p{index}": {"type": "string"}},
                    },
                ]
            }
    if request:
        path_item: dict[str, object] = {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/Pet"}
                        }
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
    else:
        path_item = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Pet"}
                            }
                        },
                    }
                }
            }
        }
    paths: dict[str, object] = {"/pets": path_item}
    if shared_collar:
        paths["/collars"] = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Collar"}
                            }
                        },
                    }
                }
            }
        }
    if request_dog:
        paths["/orders"] = {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/Dog"}
                        }
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
    if extra:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")


def test_pinned_engine_safe_discriminator_changes_stay_non_breaking() -> None:
    optional_pet = _compare(
        _safe_discriminator_openapi(),
        _safe_discriminator_openapi(optional_pet=True, extra=True),
    )
    assert optional_pet.classification is CompatibilityClassification.NON_BREAKING
    optional_dog = _compare(
        _safe_discriminator_openapi(oneof=True),
        _safe_discriminator_openapi(oneof=True, optional_dog=True, extra=True),
    )
    assert optional_dog.classification is CompatibilityClassification.NON_BREAKING
    optional_request = _compare(
        _safe_discriminator_openapi(request=True),
        _safe_discriminator_openapi(request=True, optional_pet=True, extra=True),
    )
    assert optional_request.classification is CompatibilityClassification.NON_BREAKING
    shared = _compare(
        _safe_discriminator_openapi(shared_collar=True),
        _safe_discriminator_openapi(
            shared_collar=True, optional_collar=True, extra=True
        ),
    )
    assert shared.classification is CompatibilityClassification.NON_BREAKING
    added = _compare(
        _safe_discriminator_openapi(),
        _safe_discriminator_openapi(add_cat=True, extra=True),
    )
    assert added.classification is CompatibilityClassification.NON_BREAKING
    extension = _compare(
        _safe_discriminator_openapi(),
        _safe_discriminator_openapi(dog_extension=True, extra=True),
    )
    assert extension.classification is CompatibilityClassification.NON_BREAKING
    many = _compare(
        _safe_discriminator_openapi(subtypes=800),
        _safe_discriminator_openapi(subtypes=800, extra=True),
    )
    assert many.classification is CompatibilityClassification.NON_BREAKING
    _not_non_breaking(
        _compare(
            _safe_discriminator_openapi(request_dog=True),
            _safe_discriminator_openapi(
                request_dog=True, bark_type="integer", extra=True
            ),
        )
    )


def _components_only_openapi(*, version: str, id_type: str = "string") -> bytes:
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": version},
            "components": {
                "schemas": {
                    "Order": {
                        "type": "object",
                        "properties": {
                            "id": {"type": id_type},
                            "total": {"type": "number"},
                        },
                    }
                }
            },
        }
    ).encode("utf-8")


def test_pinned_engine_components_only_schema_change_is_not_non_breaking() -> None:
    _not_non_breaking(
        _compare(
            _components_only_openapi(version="1.0.0"),
            _components_only_openapi(version="1.1.0", id_type="integer"),
        )
    )
    version_only = _compare(
        _components_only_openapi(version="1.0.0"),
        _components_only_openapi(version="1.1.0"),
    )
    assert version_only.classification is CompatibilityClassification.NON_BREAKING
    parameter = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1.0.0"},
        "components": {
            "parameters": {
                "Q": {"name": "q", "in": "query", "schema": {"type": "string"}}
            }
        },
    }
    changed_parameter = json.loads(json.dumps(parameter))
    changed_parameter["info"]["version"] = "1.1.0"
    changed_parameter["components"]["parameters"]["Q"]["schema"]["type"] = "integer"
    _not_non_breaking(
        _compare(json.dumps(parameter).encode("utf-8"), json.dumps(changed_parameter).encode("utf-8"))
    )
    response = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1.0.0"},
        "components": {
            "responses": {
                "R": {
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
            }
        },
    }
    changed_response = json.loads(json.dumps(response))
    changed_response["info"]["version"] = "1.1.0"
    changed_response["components"]["responses"]["R"]["content"]["application/json"][
        "schema"
    ]["properties"]["id"]["type"] = "integer"
    _not_non_breaking(
        _compare(json.dumps(response).encode("utf-8"), json.dumps(changed_response).encode("utf-8"))
    )
    baseline = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "components": {
            "schemas": {
                "X": {"type": "object", "properties": {"a": {"type": "string"}}}
            }
        },
    }
    changed = json.loads(json.dumps(baseline))
    changed["info"]["version"] = "2"
    changed["paths"] = {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}}
    changed["components"]["schemas"]["X"]["properties"]["a"]["type"] = "integer"
    _not_non_breaking(
        _compare(json.dumps(baseline).encode("utf-8"), json.dumps(changed).encode("utf-8"))
    )
    added_only = json.loads(json.dumps(baseline))
    added_only["paths"] = {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}}
    added = _compare(
        json.dumps(baseline).encode("utf-8"), json.dumps(added_only).encode("utf-8")
    )
    assert added.classification is CompatibilityClassification.NON_BREAKING
    empty_paths = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {},
        "components": {
            "parameters": {
                "Q": {"name": "q", "in": "query", "schema": {"type": "string"}}
            }
        },
    }
    changed_parameter = json.loads(json.dumps(empty_paths))
    changed_parameter["info"]["version"] = "2"
    changed_parameter["paths"] = {
        "/a": {"get": {"responses": {"200": {"description": "ok"}}}}
    }
    changed_parameter["components"]["parameters"]["Q"]["schema"]["type"] = "integer"
    _not_non_breaking(
        _compare(
            json.dumps(empty_paths).encode("utf-8"),
            json.dumps(changed_parameter).encode("utf-8"),
        )
    )


def _wrapped_parent_request_subtype_openapi(
    kind: str, *, optional: bool = False, extra: bool = False
) -> bytes:
    dog_member: dict[str, object] = {
        "type": "object",
        "properties": {"bark": {"type": "string"}},
    }
    if not optional:
        dog_member["required"] = ["bark"]
    puppy_member: dict[str, object] = {
        "type": "object",
        "properties": {"pup": {"type": "string"}},
    }
    if not optional:
        puppy_member["required"] = ["pup"]
    if kind == "envelope":
        schemas: dict[str, object] = {
            "Envelope": {
                "type": "object",
                "properties": {"data": {"$ref": "#/components/schemas/Page"}},
            },
            "Page": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {"$ref": "#/components/schemas/Pet"},
                    }
                },
            },
            "Pet": {
                "type": "object",
                "properties": {
                    "petType": {"type": "string"},
                    "name": {"type": "string"},
                },
                "discriminator": {"propertyName": "petType"},
            },
            "Dog": {"allOf": [{"$ref": "#/components/schemas/Pet"}, dog_member]},
        }
        response_schema: dict[str, object] = {"$ref": "#/components/schemas/Envelope"}
        request_path = "/dogs"
        request_name = "Dog"
    elif kind == "grandchild":
        schemas = {
            "Pet": {
                "type": "object",
                "properties": {"petType": {"type": "string"}},
                "discriminator": {"propertyName": "petType"},
            },
            "Dog": {
                "allOf": [
                    {"$ref": "#/components/schemas/Pet"},
                    {"type": "object", "properties": {"bark": {"type": "string"}}},
                ]
            },
            "Puppy": {"allOf": [{"$ref": "#/components/schemas/Dog"}, puppy_member]},
        }
        response_schema = {
            "type": "array",
            "items": {"$ref": "#/components/schemas/Pet"},
        }
        request_path = "/puppies"
        request_name = "Puppy"
    elif kind == "mapping":
        dog: dict[str, object] = {
            "type": "object",
            "properties": {
                "petType": {"type": "string"},
                "bark": {"type": "string"},
            },
        }
        if not optional:
            dog["required"] = ["bark"]
        schemas = {
            "Pet": {
                "type": "object",
                "properties": {"petType": {"type": "string"}},
                "discriminator": {
                    "propertyName": "petType",
                    "mapping": {"dog": "Dog"},
                },
            },
            "Dog": dog,
        }
        response_schema = {
            "type": "array",
            "items": {"$ref": "#/components/schemas/Pet"},
        }
        request_path = "/dogs"
        request_name = "Dog"
    else:
        raise AssertionError(kind)
    paths: dict[str, object] = {
        "/pets": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": response_schema}},
                    }
                }
            }
        },
        request_path: {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": f"#/components/schemas/{request_name}"}
                        }
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        },
    }
    if extra:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")


def test_pinned_engine_wrapped_discriminator_request_use_is_not_non_breaking() -> None:
    for kind in ("envelope", "grandchild", "mapping"):
        _not_non_breaking(
            _compare(
                _wrapped_parent_request_subtype_openapi(kind),
                _wrapped_parent_request_subtype_openapi(
                    kind, optional=True, extra=True
                ),
            )
        )


def test_pinned_engine_array_mapping_and_removed_subtype_stay_closed() -> None:
    dog_props = {"petType": {"type": "string"}, "bark": {"type": "string"}}
    array_base = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/pets": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "array",
                                        "items": {
                                            "$ref": "#/components/schemas/Pet"
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "Pet": {
                    "oneOf": [
                        {"$ref": "#/components/schemas/Dog"},
                        {"$ref": "#/components/schemas/Cat"},
                    ],
                    "discriminator": {
                        "propertyName": "petType",
                        "mapping": {
                            "dog": "#/components/schemas/Dog",
                            "cat": "#/components/schemas/Cat",
                        },
                    },
                },
                "Dog": {"type": "object", "properties": dog_props},
                "Cat": {
                    "type": "object",
                    "properties": {
                        "petType": {"type": "string"},
                        "meow": {"type": "string"},
                    },
                },
            }
        },
    }
    array_after = json.loads(json.dumps(array_base))
    array_after["paths"]["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    array_after["components"]["schemas"]["Dog"]["properties"]["nick"] = {
        "type": "string"
    }
    optional = _compare(
        json.dumps(array_base).encode("utf-8"),
        json.dumps(array_after).encode("utf-8"),
    )
    assert optional.classification is CompatibilityClassification.NON_BREAKING
    many = _compare(
        _safe_discriminator_openapi(subtypes=400),
        _safe_discriminator_openapi(subtypes=400, extra=True),
    )
    assert many.classification is CompatibilityClassification.NON_BREAKING
    removed_base = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/pets": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Pet"}
                                }
                            },
                        }
                    }
                }
            },
            "/cats": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Cat"}
                                }
                            },
                        }
                    }
                }
            },
        },
        "components": {
            "schemas": {
                "Pet": {
                    "type": "object",
                    "properties": {"petType": {"type": "string"}},
                    "discriminator": {"propertyName": "petType"},
                },
                "Dog": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Pet"},
                        {
                            "type": "object",
                            "properties": {"bark": {"type": "string"}},
                        },
                    ]
                },
                "Cat": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Pet"},
                        {
                            "type": "object",
                            "properties": {"meow": {"type": "string"}},
                        },
                    ]
                },
            }
        },
    }
    removed_after = json.loads(json.dumps(removed_base))
    removed_after["paths"]["/cats"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["$ref"] = "#/components/schemas/Kitty"
    removed_after["components"]["schemas"]["Kitty"] = removed_after["components"][
        "schemas"
    ].pop("Cat")
    removed_after["components"]["schemas"]["Dog"]["allOf"][1]["properties"]["bark"][
        "type"
    ] = "integer"
    _not_non_breaking(
        _compare(
            json.dumps(removed_base).encode("utf-8"),
            json.dumps(removed_after).encode("utf-8"),
        )
    )


def _linked_operations_openapi(
    *, extra: bool = False, discriminate: bool = False, count: int = 300
) -> bytes:
    schemas: dict[str, object] = {}
    for index in range(count):
        properties: dict[str, object] = {"value": {"type": "string"}}
        if index + 1 < count:
            properties["next"] = {"$ref": f"#/components/schemas/S{index + 1}"}
        schemas[f"S{index}"] = {"type": "object", "properties": properties}
    if discriminate:
        schemas["Pet"] = {
            "type": "object",
            "properties": {"petType": {"type": "string"}},
            "discriminator": {"propertyName": "petType"},
        }
        schemas["Dog"] = {
            "allOf": [
                {"$ref": "#/components/schemas/Pet"},
                {
                    "type": "object",
                    "properties": {
                        "bark": {"type": "string"},
                        "link": {"$ref": "#/components/schemas/S0"},
                    },
                },
            ]
        }
    paths: dict[str, object] = {}
    for index in range(count):
        ref = (
            "#/components/schemas/Dog"
            if discriminate
            else "#/components/schemas/S0"
        )
        paths[f"/p{index}"] = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": {"$ref": ref}}},
                    }
                }
            }
        }
    if extra:
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")


def test_pinned_engine_linked_operations_endpoint_only_stays_non_breaking() -> None:
    plain = _compare(
        _linked_operations_openapi(),
        _linked_operations_openapi(extra=True),
    )
    assert plain.classification is CompatibilityClassification.NON_BREAKING
    discriminated = _compare(
        _linked_operations_openapi(discriminate=True),
        _linked_operations_openapi(discriminate=True, extra=True),
    )
    assert discriminated.classification is CompatibilityClassification.NON_BREAKING


def test_pinned_engine_stability_drop_keeps_new_deprecation() -> None:
    def _spec(*, alpha: bool, deprecated: bool, param_deprecated: bool) -> bytes:
        get: dict[str, object] = {
            "parameters": [
                {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": "string"},
                    **({"deprecated": True} if param_deprecated else {}),
                }
            ],
            "responses": {"200": {"description": "ok"}},
        }
        if alpha:
            get["x-stability-level"] = "alpha"
        if deprecated:
            get["deprecated"] = True
        return _openapi({"/items": {"get": get}})

    endpoint = _compare(
        _spec(alpha=False, deprecated=False, param_deprecated=False),
        _spec(alpha=True, deprecated=True, param_deprecated=False),
    )
    assert "endpoint-deprecated" in _change_ids(endpoint)
    parameter = _compare(
        _spec(alpha=False, deprecated=False, param_deprecated=False),
        _spec(alpha=True, deprecated=False, param_deprecated=True),
    )
    assert "request-parameter-deprecated" in _change_ids(parameter)
