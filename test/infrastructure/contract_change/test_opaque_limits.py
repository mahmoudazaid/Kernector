"""Opaque comparison stays bounded on mutual and deep ``$ref`` graphs."""

from __future__ import annotations

import json

import pytest

from infrastructure.contract_change import opaque
from infrastructure.contract_change.opaque import opaque_surfaces_differ


def _mutual_spec(*, pattern: str) -> bytes:
    document = {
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
                                    "schema": {"$ref": "#/components/schemas/A"}
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "A": {
                    "type": "object",
                    "properties": {"b": {"$ref": "#/components/schemas/B"}},
                },
                "B": {
                    "type": "object",
                    "properties": {
                        "a": {"$ref": "#/components/schemas/A"},
                        "code": {"type": "string", "pattern": pattern},
                    },
                },
            }
        },
    }
    return json.dumps(document).encode("utf-8")


def test_mutual_refs_with_silent_pattern_change_are_detected() -> None:
    assert (
        opaque_surfaces_differ(_mutual_spec(pattern="^a"), _mutual_spec(pattern="^b"))
        is True
    )


def test_identical_mutual_refs_are_not_a_mismatch() -> None:
    raw = _mutual_spec(pattern="^a")
    assert opaque_surfaces_differ(raw, raw) is False


def _recursive_param_spec() -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "q",
                            "in": "query",
                            "schema": {"$ref": "#/components/schemas/Node"},
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "child": {"$ref": "#/components/schemas/Node"},
                    },
                }
            }
        },
    }
    return json.dumps(document).encode("utf-8")


def _renamed_header_and_body(*, name: str, enum: list[str]) -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": f"#/components/schemas/{name}"}
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                },
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {
                                "X-Status": {
                                    "schema": {"$ref": f"#/components/schemas/{name}"}
                                }
                            },
                        }
                    }
                },
            }
        },
        "components": {"schemas": {name: {"type": "string", "enum": enum}}},
    }
    return json.dumps(document).encode("utf-8")


def test_identical_recursive_parameter_schema_is_not_a_limit() -> None:
    raw = _recursive_param_spec()
    assert opaque_surfaces_differ(raw, raw) is False


def test_recursive_parameter_does_not_hide_an_unrelated_endpoint_add() -> None:
    baseline = json.loads(_recursive_param_spec())
    candidate = json.loads(_recursive_param_spec())
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert (
        opaque_surfaces_differ(
            json.dumps(baseline).encode("utf-8"),
            json.dumps(candidate).encode("utf-8"),
        )
        is False
    )


def test_renamed_ref_header_enum_change_is_detected_across_hash_seeds() -> None:
    import os
    import subprocess
    import sys

    baseline = _renamed_header_and_body(name="Status", enum=["ok"])
    candidate = _renamed_header_and_body(name="OrderStatus", enum=["ok", "void"])
    script = (
        "import json,sys;"
        "from infrastructure.contract_change.opaque import opaque_surfaces_differ;"
        "print(opaque_surfaces_differ(bytes.fromhex(sys.argv[1]), bytes.fromhex(sys.argv[2])))"
    )
    for seed in range(8):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = str(seed)
        env["PYTHONPATH"] = "."
        completed = subprocess.run(
            [sys.executable, "-c", script, baseline.hex(), candidate.hex()],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        assert completed.stdout.strip() == "True", seed


def _code_root_and_nested(*, max_length: int) -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "parameters": [
                        {
                            "name": "one",
                            "in": "query",
                            "schema": {"$ref": "#/components/schemas/Code"},
                        },
                        {
                            "name": "many",
                            "in": "query",
                            "schema": {
                                "type": "array",
                                "items": {"$ref": "#/components/schemas/Code"},
                            },
                        },
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        "components": {
            "schemas": {"Code": {"type": "string", "maxLength": max_length}}
        },
    }
    return json.dumps(document).encode("utf-8")


def test_nested_limit_change_is_detected_across_hash_seeds() -> None:
    import os
    import subprocess
    import sys

    baseline = _code_root_and_nested(max_length=5)
    candidate = _code_root_and_nested(max_length=9)
    script = (
        "import sys;"
        "from infrastructure.contract_change.opaque import opaque_surfaces_differ;"
        "print(opaque_surfaces_differ(bytes.fromhex(sys.argv[1]), bytes.fromhex(sys.argv[2])))"
    )
    for seed in range(8):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = str(seed)
        env["PYTHONPATH"] = "."
        completed = subprocess.run(
            [sys.executable, "-c", script, baseline.hex(), candidate.hex()],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        assert completed.stdout.strip() == "True", seed


def test_opaque_visit_limit_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opaque, "_VISIT_LIMIT", 1)
    result = opaque_surfaces_differ(_mutual_spec(pattern="^a"), _mutual_spec(pattern="^b"))
    assert result is None


def _large_unique_spec(*, operations: int, properties: int, extra: bool = False) -> bytes:
    paths: dict[str, object] = {}
    schema = {
        "type": "object",
        "properties": {
            f"f{index}": {"type": "string", "minLength": 1}
            for index in range(properties)
        },
    }
    for index in range(operations):
        paths[f"/p{index}"] = {
            "get": {
                "parameters": [{"name": "q", "in": "query", "schema": schema}],
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": schema}},
                    }
                },
            },
            "post": {
                "requestBody": {
                    "content": {"application/json": {"schema": schema}}
                },
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": schema}},
                    }
                },
            },
        }
    if extra:
        paths["/new"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
        }
    ).encode("utf-8")


def test_large_generated_spec_stays_within_opaque_visit_budget() -> None:
    baseline = _large_unique_spec(operations=400, properties=30)
    candidate = _large_unique_spec(operations=400, properties=30, extra=True)
    assert opaque_surfaces_differ(baseline, candidate) is False


def test_fully_renamed_enum_of_several_thousand_values_finishes_inside_budget() -> None:
    import time

    def spec(prefix: str) -> bytes:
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
                                                "type": "string",
                                                "enum": [
                                                    f"{prefix}{index}"
                                                    for index in range(4000)
                                                ],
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

    started = time.monotonic()
    result = opaque_surfaces_differ(spec("left-"), spec("right-"))
    elapsed = time.monotonic() - started
    assert elapsed < 2.5
    assert result in (False, None)
