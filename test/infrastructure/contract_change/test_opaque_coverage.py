"""Representative opaque misses from the pinned unreported sample."""

from __future__ import annotations

import json
from pathlib import Path

from infrastructure.contract_change.opaque import opaque_surfaces_differ

_CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "spikes"
        / "735_api_contract_change"
        / "opaque_unreported_cases.json"
    ).read_text(encoding="utf-8")
)


def _spec(header: dict) -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {"X-Test": header},
                        }
                    }
                }
            }
        },
    }
    return json.dumps(document).encode("utf-8")


def test_representative_header_pattern_is_an_opaque_mismatch() -> None:
    case = next(item for item in _CASES if item["id"] == "header_pattern")
    assert (
        opaque_surfaces_differ(_spec(case["base_header"]), _spec(case["cand_header"]))
        is True
    )


def test_identical_documents_are_not_an_opaque_mismatch() -> None:
    raw = _spec({"schema": {"type": "string"}})
    assert opaque_surfaces_differ(raw, raw) is False


def _link_spec(
    *, param: str, expr: str, include: bool = True, via_ref: bool = False
) -> bytes:
    link: dict[str, object] = {"operationId": "getUser"}
    if include:
        link["parameters"] = {param: expr}
    else:
        link["parameters"] = {}
    response_link: object = (
        {"$ref": "#/components/links/UserLink"} if via_ref else link
    )
    document: dict[str, object] = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/users": {
                "get": {
                    "responses": {
                        "200": {"description": "ok", "links": {"User": response_link}}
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
    }
    if via_ref:
        document["components"] = {"links": {"UserLink": link}}
    return json.dumps(document).encode("utf-8")


def test_text_named_link_parameter_change_is_an_opaque_mismatch() -> None:
    for via_ref in (False, True):
        for param in ("tenant", "x-tenant", "tags"):
            assert (
                opaque_surfaces_differ(
                    _link_spec(param=param, expr="$response.body#/id", via_ref=via_ref),
                    _link_spec(
                        param=param, expr="$response.body#/userId", via_ref=via_ref
                    ),
                )
                is True
            )
            assert (
                opaque_surfaces_differ(
                    _link_spec(param=param, expr="$response.body#/id", via_ref=via_ref),
                    _link_spec(
                        param=param,
                        expr="$response.body#/id",
                        include=False,
                        via_ref=via_ref,
                    ),
                )
                is True
            )


def test_shared_example_value_edit_is_not_an_opaque_mismatch() -> None:
    def spec(value: str) -> bytes:
        return json.dumps(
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
                                            "schema": {"type": "string"},
                                            "examples": {
                                                "sample": {
                                                    "$ref": "#/components/examples/Sample"
                                                }
                                            },
                                        }
                                    },
                                }
                            }
                        }
                    }
                },
                "components": {"examples": {"Sample": {"value": value}}},
            }
        ).encode("utf-8")

    assert opaque_surfaces_differ(spec("old"), spec("new")) is False


def test_literal_object_key_named_title_is_an_opaque_mismatch() -> None:
    def pattern_const(value: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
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
                                        "patternProperties": {
                                            "^x": {"const": {"title": value}}
                                        },
                                    },
                                }
                            ],
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                },
            }
        ).encode("utf-8")

    def link_body(value: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/users": {
                        "get": {
                            "responses": {
                                "200": {
                                    "description": "ok",
                                    "links": {
                                        "User": {
                                            "operationId": "getUser",
                                            "requestBody": {"title": value},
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
            }
        ).encode("utf-8")

    assert opaque_surfaces_differ(pattern_const("a"), pattern_const("b")) is True
    assert opaque_surfaces_differ(link_body("a"), link_body("b")) is True


def test_boolean_and_number_literals_are_an_opaque_mismatch() -> None:
    def query_const(value: object) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/a": {
                        "get": {
                            "parameters": [
                                {
                                    "name": "q",
                                    "in": "query",
                                    "schema": {"const": value},
                                }
                            ],
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                },
            }
        ).encode("utf-8")

    def nested_default(value: object) -> bytes:
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/a": {
                        "get": {
                            "parameters": [
                                {
                                    "name": "q",
                                    "in": "query",
                                    "schema": {
                                        "type": "array",
                                        "items": {"default": value},
                                    },
                                }
                            ],
                            "responses": {"200": {"description": "ok"}},
                        }
                    }
                },
            }
        ).encode("utf-8")

    def link_param(value: object) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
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
            }
        ).encode("utf-8")

    assert opaque_surfaces_differ(query_const(1), query_const(True)) is True
    assert opaque_surfaces_differ(query_const(0), query_const(False)) is True
    assert opaque_surfaces_differ(nested_default(1), nested_default(True)) is True
    assert opaque_surfaces_differ(link_param(1), link_param(True)) is True
    assert opaque_surfaces_differ(query_const(1), query_const(1.0)) is False


def _parameter_content_spec(media: str, location: str = "query") -> bytes:
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": location,
                                "content": {media: {"schema": {"type": "object"}}},
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")


def test_parameter_content_media_type_rename_is_an_opaque_mismatch() -> None:
    baseline = _parameter_content_spec("application/json")
    for media in (
        "application/xml",
        "text/plain",
        "application/cbor",
        "application/vnd.x+json",
    ):
        assert opaque_surfaces_differ(baseline, _parameter_content_spec(media)) is True
    assert (
        opaque_surfaces_differ(
            _parameter_content_spec("application/json", "cookie"),
            _parameter_content_spec("application/xml", "cookie"),
        )
        is True
    )
