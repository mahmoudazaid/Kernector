"""Offline SpecificationNormalizer regression suite (#736)."""

from __future__ import annotations

import copy
import json
import socket

import pytest

from domain.contract_change.models import (
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationFidelity,
    NormalizationSuccess,
    ReferencedContractDocument,
)
from infrastructure.contract_change import bundle as bundle_mod
from test.infrastructure.contract_change.conftest import (
    MIN_OAS30,
    MIN_OAS31,
    MIN_SWAGGER2,
    make_input,
    normalizer,
)


def test_oas30_json_success() -> None:
    result = normalizer().normalize(make_input(MIN_OAS30, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationSuccess)
    assert result.spec.normalized_format == "openapi_3_0"
    assert result.spec.original.raw_bytes  # provenance preserved
    assert result.spec.fidelity in {
        NormalizationFidelity.EXACT,
        NormalizationFidelity.EQUIVALENT,
    }


def test_oas31_yaml_success() -> None:
    import yaml

    text = yaml.safe_dump(MIN_OAS31, sort_keys=False)
    result = normalizer().normalize(
        make_input(text, media_hint="yaml", declared_format="openapi_3_1")
    )
    assert isinstance(result, NormalizationSuccess)
    assert result.spec.normalized_format == "openapi_3_1"


def test_parse_error_malformed_json() -> None:
    result = normalizer().normalize(
        make_input("{not-json", media_hint="json", declared_format="unknown")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_parse_error_duplicate_yaml_keys() -> None:
    payload = "openapi: 3.0.3\nopenapi: 3.0.3\ninfo:\n  title: t\n  version: '1'\npaths: {}\n"
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "duplicate" in result.message


def test_parse_error_unsafe_yaml_tag() -> None:
    payload = "!!python/object/apply:os.system ['echo pwned']\n"
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="unknown")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_unsupported_version() -> None:
    doc = {
        "openapi": "4.0.0",
        "info": {"title": "t", "version": "1"},
        "paths": {},
    }
    result = normalizer().normalize(make_input(doc, declared_format="unknown"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_VERSION


def test_invalid_spec() -> None:
    doc = {
        "openapi": "3.0.3",
        "info": {"title": "t"},  # missing version
        "paths": {},
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC


def test_swagger_convert_success_equivalence() -> None:
    result = normalizer().normalize(
        make_input(MIN_SWAGGER2, declared_format="swagger_2")
    )
    assert isinstance(result, NormalizationSuccess)
    assert result.spec.fidelity is NormalizationFidelity.EQUIVALENT
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    assert body["openapi"].startswith("3.")
    pet = body["components"]["schemas"]["Pet"]["properties"]["name"]
    assert pet.get("nullable") is True
    get_params = body["paths"]["/pets"]["get"]["parameters"]
    assert get_params[0]["style"] == "form"
    assert get_params[0]["explode"] is False
    assert "requestBody" in body["paths"]["/pets"]["post"]
    assert "api_key" in body["components"]["securitySchemes"]


def test_ref_remote_rejected() -> None:
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "https://example.com/schema.json"
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "remote" in result.message


def test_ref_escape_rejected() -> None:
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "../secret.json"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE


def test_ref_missing_file() -> None:
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "missing.json"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "missing" in result.message


def test_ref_cycle() -> None:
    a = {"$ref": "b.json"}
    b = {"$ref": "a.json"}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {"schema": {"$ref": "a.json"}}
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="a.json",
            raw_bytes=(json.dumps(a) + "\n").encode(),
        ),
        ReferencedContractDocument(
            relative_path="b.json",
            raw_bytes=(json.dumps(b) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC
    assert "cycle" in result.message


def test_ref_nested_fragment_in_companion_rejected() -> None:
    companion = {
        "type": "object",
        "properties": {"inner": {"$ref": "#/definitions/Hidden"}},
        "definitions": {"Hidden": {"type": "string"}},
    }
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "comp.json"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="comp.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "nested" in result.message and "fragment" in result.message


def test_fingerprint_repeatability_and_provenance() -> None:
    doc = make_input(MIN_OAS30, declared_format="openapi_3_0")
    n = normalizer()
    first = n.normalize(doc)
    second = n.normalize(doc)
    assert isinstance(first, NormalizationSuccess)
    assert isinstance(second, NormalizationSuccess)
    assert first.spec.normalized_fingerprint == second.spec.normalized_fingerprint
    assert first.spec.normalized_bytes == second.spec.normalized_bytes
    assert first.spec.original is doc or first.spec.original == doc
    assert first.spec.original.content_fingerprint == doc.content_fingerprint


def test_offline_no_network_during_swagger_normalize() -> None:
    hits: list[object] = []
    real = socket.socket

    class Blocked(real):  # type: ignore[valid-type,misc]
        def connect(self, *args, **kwargs):  # noqa: ANN002,ANN003
            hits.append(args)
            raise OSError("network blocked in test")

    socket.socket = Blocked  # type: ignore[misc]
    try:
        result = normalizer().normalize(
            make_input(MIN_SWAGGER2, declared_format="swagger_2")
        )
    finally:
        socket.socket = real  # type: ignore[misc]
    assert hits == []
    assert isinstance(result, NormalizationSuccess)


def test_declared_format_mismatch() -> None:
    result = normalizer().normalize(
        make_input(MIN_SWAGGER2, declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC


def test_relative_ref_bundle_success() -> None:
    companion = {"type": "string", "minLength": 1}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "pet-name.json"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="pet-name.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    schema = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["type"] == "string"


def test_normalization_loss_from_converter(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.contract_change import convert_swagger as convert_mod
    from infrastructure.contract_change import spec_normalizer as normalizer_mod

    def fake_convert(document, *, target_version):  # noqa: ANN001
        raise convert_mod.SwaggerConversionError(
            "normalization_loss", "lossy conversion: collectionFormat tsv"
        )

    monkeypatch.setattr(normalizer_mod, "convert_swagger2", fake_convert)
    result = normalizer().normalize(
        make_input(MIN_SWAGGER2, declared_format="swagger_2")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.NORMALIZATION_LOSS


def test_build_specification_normalizer_wiring() -> None:
    from composition.contract_change import build_specification_normalizer

    assert build_specification_normalizer().__class__.__name__ == (
        "OfflineSpecificationNormalizer"
    )


def test_parse_error_duplicate_json_keys() -> None:
    payload = (
        '{"openapi":"3.0.3","info":{"title":"t","version":"1"},'
        '"paths":{"/a":{"get":{"responses":{"200":{"description":"ok"}}}},'
        '"/a":{"post":{"responses":{"200":{"description":"ok"}}}}}}'
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="json", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "duplicate" in result.message


def test_yaml_date_example_stays_string() -> None:
    payload = """
openapi: 3.0.3
info:
  title: t
  version: "1"
paths:
  /x:
    get:
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                type: string
                format: date
                example: 2024-01-15
"""
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationSuccess)
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    example = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["example"]
    assert example == "2024-01-15"


def test_yaml_binary_tag_fails_closed() -> None:
    payload = """
openapi: 3.0.3
info:
  title: t
  version: "1"
  x-blob: !!binary aGVsbG8=
paths: {}
"""
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "canonical" in result.message or "serializ" in result.message.lower()


def test_json_lone_surrogate_fails_closed() -> None:
    payload = (
        b'{"openapi":"3.0.3","info":{"title":"\\ud800","version":"1"},"paths":{}}\n'
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="json", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_json_nan_fails_closed() -> None:
    payload = (
        b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},'
        b'"paths":{},"x-n":NaN}\n'
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="json", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_invalid_swagger_before_convert() -> None:
    bad = copy.deepcopy(MIN_SWAGGER2)
    bad["info"] = {}
    del bad["paths"]["/pets"]["post"]["responses"]
    result = normalizer().normalize(make_input(bad, declared_format="swagger_2"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC


def test_duplicate_swagger_operation_id_invalid() -> None:
    bad = copy.deepcopy(MIN_SWAGGER2)
    bad["paths"]["/pets"]["get"]["operationId"] = "pets_list"
    bad["paths"]["/pets"]["post"]["operationId"] = "pets_list"
    result = normalizer().normalize(make_input(bad, declared_format="swagger_2"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC


def test_swagger_operation_id_restored_and_distinguishes_rename() -> None:
    with_dot = copy.deepcopy(MIN_SWAGGER2)
    with_dot["paths"]["/pets"]["get"]["operationId"] = "pets.list"
    with_dot["paths"]["/pets"]["post"]["operationId"] = "pets.create"
    with_underscore = copy.deepcopy(with_dot)
    with_underscore["paths"]["/pets"]["get"]["operationId"] = "pets_list"

    first = normalizer().normalize(make_input(with_dot, declared_format="swagger_2"))
    second = normalizer().normalize(
        make_input(with_underscore, declared_format="swagger_2")
    )
    assert isinstance(first, NormalizationSuccess)
    assert isinstance(second, NormalizationSuccess)
    body = json.loads(first.spec.normalized_bytes.decode("utf-8"))
    assert body["paths"]["/pets"]["get"]["operationId"] == "pets.list"
    assert body["paths"]["/pets"]["post"]["operationId"] == "pets.create"
    assert "operationId" not in json.loads(
        normalizer()
        .normalize(make_input(MIN_SWAGGER2, declared_format="swagger_2"))
        .spec.normalized_bytes.decode("utf-8")  # type: ignore[union-attr]
    )["paths"]["/pets"]["get"]
    assert first.spec.normalized_fingerprint != second.spec.normalized_fingerprint


def test_swagger_oas_operation_id_equivalence_pair() -> None:
    swagger = copy.deepcopy(MIN_SWAGGER2)
    swagger["paths"]["/pets"]["get"]["operationId"] = "pets.list"
    swagger["paths"]["/pets"]["post"]["operationId"] = "pets.create"
    oas = {
        "openapi": "3.0.3",
        "info": {"title": "Demo", "version": "1.0.0"},
        "servers": [{"url": "https://example.com/api"}],
        "paths": {
            "/pets": {
                "get": {
                    "operationId": "pets.list",
                    "parameters": [
                        {
                            "name": "tags",
                            "in": "query",
                            "schema": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "style": "form",
                            "explode": False,
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Pet"}
                                }
                            },
                        }
                    },
                },
                "post": {
                    "operationId": "pets.create",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Pet"}
                            }
                        },
                    },
                    "responses": {"201": {"description": "created"}},
                },
            }
        },
        "components": {
            "schemas": {
                "Pet": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "integer", "format": "int64"},
                        "name": {"type": "string", "nullable": True},
                    },
                }
            },
            "securitySchemes": {
                "api_key": {"type": "apiKey", "name": "api_key", "in": "header"}
            },
        },
    }
    sw_result = normalizer().normalize(make_input(swagger, declared_format="swagger_2"))
    oas_result = normalizer().normalize(make_input(oas, declared_format="openapi_3_0"))
    assert isinstance(sw_result, NormalizationSuccess)
    assert isinstance(oas_result, NormalizationSuccess)
    sw_body = json.loads(sw_result.spec.normalized_bytes.decode("utf-8"))
    oas_body = json.loads(oas_result.spec.normalized_bytes.decode("utf-8"))
    assert (
        sw_body["paths"]["/pets"]["get"]["operationId"]
        == oas_body["paths"]["/pets"]["get"]["operationId"]
        == "pets.list"
    )
    assert (
        sw_body["paths"]["/pets"]["post"]["operationId"]
        == oas_body["paths"]["/pets"]["post"]["operationId"]
        == "pets.create"
    )


def test_internal_ref_with_siblings_allowed() -> None:
    doc = copy.deepcopy(MIN_OAS31)
    doc["components"] = {"schemas": {"Pet": {"type": "object"}}}
    doc["paths"] = {
        "/x": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/Pet",
                                    "description": "a pet",
                                }
                            }
                        },
                    }
                }
            }
        }
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_1"))
    assert isinstance(result, NormalizationSuccess)
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    schema = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["$ref"] == "#/components/schemas/Pet"
    assert schema["description"] == "a pet"


def test_relative_ref_with_json_pointer_success() -> None:
    companion = {"Pet": {"type": "object", "properties": {"id": {"type": "integer"}}}}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "common.json#/Pet"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="common.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    schema = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["type"] == "object"
    assert "id" in schema["properties"]


def test_pointer_subtree_fragment_ref_only_checks_selected() -> None:
    companion = {
        "Pet": {"type": "string"},
        "Other": {"$ref": "#/Pet"},
    }
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "lib.json#/Pet"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="lib.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)


def test_deep_inline_schema_does_not_hit_ref_depth() -> None:
    node: dict = {"type": "object", "properties": {"leaf": {"type": "string"}}}
    for _ in range(20):
        node = {"type": "object", "properties": {"n": node}}
    doc = copy.deepcopy(MIN_OAS30)
    doc["paths"] = {
        "/x": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": node}},
                    }
                }
            }
        }
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationSuccess)


def test_repeated_same_companion_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle_mod, "_MAX_DISTINCT_FILES", 1)
    companion = {"type": "string"}
    doc = copy.deepcopy(MIN_OAS30)
    schema_ref = {"$ref": "schemas/Error.json"}
    doc["paths"] = {
        "/a": {
            "get": {
                "responses": {
                    "400": {
                        "description": "bad",
                        "content": {"application/json": {"schema": schema_ref}},
                    },
                    "404": {
                        "description": "missing",
                        "content": {"application/json": {"schema": schema_ref}},
                    },
                    "500": {
                        "description": "err",
                        "content": {"application/json": {"schema": schema_ref}},
                    },
                }
            }
        }
    }
    refs = (
        ReferencedContractDocument(
            relative_path="schemas/Error.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)


def test_distinct_file_fanout_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle_mod, "_MAX_DISTINCT_FILES", 1)
    doc = copy.deepcopy(MIN_OAS30)
    doc["paths"] = {
        "/a": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {"schema": {"$ref": "one.json"}}
                        },
                    },
                    "201": {
                        "description": "created",
                        "content": {
                            "application/json": {"schema": {"$ref": "two.json"}}
                        },
                    },
                }
            }
        }
    }
    refs = (
        ReferencedContractDocument(
            relative_path="one.json",
            raw_bytes=b'{"type":"string"}\n',
        ),
        ReferencedContractDocument(
            relative_path="two.json",
            raw_bytes=b'{"type":"integer"}\n',
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "file count" in result.message


def _swagger_no_produces(path: str, param_name: str) -> dict:
    return {
        "swagger": "2.0",
        "info": {"title": "t", "version": "1"},
        "host": "example.com",
        "schemes": ["https"],
        "paths": {
            path: {
                "get": {
                    "parameters": [
                        {
                            "name": param_name,
                            "in": "path",
                            "required": True,
                            "type": "string",
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "schema": {"type": "object"},
                        }
                    },
                }
            }
        },
    }


def test_assumption_filter_not_bypassed_by_operationid_path() -> None:
    job = normalizer().normalize(
        make_input(
            _swagger_no_produces("/jobs/{jobId}", "jobId"),
            declared_format="swagger_2",
        )
    )
    op = normalizer().normalize(
        make_input(
            _swagger_no_produces("/operations/{operationId}", "operationId"),
            declared_format="swagger_2",
        )
    )
    assert isinstance(job, NormalizationFailure)
    assert job.code is NormalizationFailureCode.NORMALIZATION_LOSS
    assert "produces" in job.message
    assert isinstance(op, NormalizationFailure)
    assert op.code is NormalizationFailureCode.NORMALIZATION_LOSS
    assert "produces" in op.message


def test_same_file_different_pointers_not_cycle() -> None:
    companion = {
        "Pet": {
            "type": "object",
            "properties": {"id": {"$ref": "common.json#/Id"}},
        },
        "Id": {"type": "integer"},
    }
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "common.json#/Pet"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="common.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)
    body = json.loads(result.spec.normalized_bytes.decode("utf-8"))
    schema = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["properties"]["id"]["type"] == "integer"


def test_cross_file_pointer_chain_not_cycle() -> None:
    a = {"A": {"$ref": "b.json"}, "C": {"type": "string"}}
    b = {"$ref": "a.json#/C"}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "a.json#/A"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="a.json",
            raw_bytes=(json.dumps(a) + "\n").encode(),
        ),
        ReferencedContractDocument(
            relative_path="b.json",
            raw_bytes=(json.dumps(b) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationSuccess)


def test_same_pointer_self_cycle_rejected() -> None:
    companion = {"A": {"$ref": "a.json#/A"}}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "a.json#/A"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = (
        ReferencedContractDocument(
            relative_path="a.json",
            raw_bytes=(json.dumps(companion) + "\n").encode(),
        ),
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.INVALID_SPEC
    assert "cycle" in result.message


def test_extreme_nesting_returns_typed_failure() -> None:
    node: dict = {"type": "string"}
    for _ in range(200):
        node = {"type": "object", "properties": {"p": node}}
    doc = copy.deepcopy(MIN_OAS30)
    doc["paths"] = {
        "/x": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": node}},
                    }
                }
            }
        }
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "nesting" in result.message or "depth" in result.message


def test_extreme_nesting_yaml_flow_sequence_parse_failure() -> None:
    # Raw text deeper than json.dumps can build; parser must not raise.
    payload = "openapi: 3.0.3\nx-a: " + ("[" * 1000) + ("]" * 1000) + "\n"
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="unknown")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "nesting" in result.message or "depth" in result.message


def test_extreme_nesting_json_array_parse_failure() -> None:
    payload = (
        '{"openapi":"3.0.3","x-a":' + ("[" * 20000) + ("]" * 20000) + "}\n"
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="json", declared_format="unknown")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "nesting" in result.message or "depth" in result.message


def test_yaml_unhashable_mapping_key_parse_error() -> None:
    payload = """
openapi: 3.0.3
info:
  title: t
  version: "1"
paths: {}
x-a:
  ? [a, b]
  : 1
"""
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="unknown")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "unhashable" in result.message


def test_ref_fanout_expanded_size_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle_mod, "_MAX_EXPANDED_NODES", 200)
    companions: dict[str, dict] = {}
    last = 5
    companions[f"f{last}.json"] = {"type": "string"}
    for i in range(last - 1, -1, -1):
        nxt = f"f{i + 1}.json"
        companions[f"f{i}.json"] = {
            "type": "object",
            "properties": {
                "a": {"$ref": nxt},
                "b": {"$ref": nxt},
            },
        }
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "f0.json"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    refs = tuple(
        ReferencedContractDocument(
            relative_path=name,
            raw_bytes=(json.dumps(body) + "\n").encode(),
        )
        for name, body in companions.items()
    )
    result = normalizer().normalize(
        make_input(doc, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "size" in result.message


def test_yaml_alias_expansion_size_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle_mod, "_MAX_EXPANDED_NODES", 500)
    lines = ["openapi: 3.0.3", "info:", "  title: t", "  version: '1'", "paths: {}"]
    lines.append("x-l0: &l0 [" + ", ".join(["a"] * 10) + "]")
    for i in range(1, 5):
        prev = f"l{i - 1}"
        lines.append(f"x-l{i}: &l{i} [" + ", ".join([f"*{prev}"] * 10) + "]")
    payload = "\n".join(lines) + "\n"
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "size" in result.message


def test_unused_companions_share_expanded_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each companion must fit under the budget alone; only the shared sum fails.
    monkeypatch.setattr(bundle_mod, "_MAX_EXPANDED_NODES", 2000)
    companion_lines = [
        "l0: &l0 [" + ", ".join(["a"] * 10) + "]",
        "l1: &l1 [" + ", ".join(["*l0"] * 10) + "]",
        "top: [" + ", ".join(["*l1"] * 5) + "]",
    ]
    companion_yaml = ("\n".join(companion_lines) + "\n").encode()

    single = normalizer().normalize(
        make_input(
            MIN_OAS30,
            declared_format="openapi_3_0",
            referenced=(
                ReferencedContractDocument(
                    relative_path="unused-0.yaml",
                    raw_bytes=companion_yaml,
                ),
            ),
        )
    )
    assert isinstance(single, NormalizationSuccess)

    refs = tuple(
        ReferencedContractDocument(
            relative_path=f"unused-{i}.yaml",
            raw_bytes=companion_yaml,
        )
        for i in range(8)
    )
    result = normalizer().normalize(
        make_input(MIN_OAS30, declared_format="openapi_3_0", referenced=refs)
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.UNSUPPORTED_FEATURE
    assert "size" in result.message


def test_malformed_ipv6_ref_is_parse_error() -> None:
    doc = copy.deepcopy(MIN_OAS30)
    doc["paths"] = {
        "/x": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "http://[::1"}
                            }
                        },
                    }
                }
            }
        }
    }
    result = normalizer().normalize(make_input(doc, declared_format="openapi_3_0"))
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR
    assert "malformed" in result.message


def test_non_decimal_pointer_index_is_parse_error() -> None:
    companion = {"items": [{"type": "string"}]}
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "c.json#/items/²"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(
        make_input(
            doc,
            declared_format="openapi_3_0",
            referenced=(
                ReferencedContractDocument(
                    relative_path="c.json",
                    raw_bytes=(json.dumps(companion) + "\n").encode("utf-8"),
                ),
            ),
        )
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_schema_property_named_ref_is_not_a_reference_object() -> None:
    props = {
        "$ref": {"type": "string"},
        "$schema": {"type": "string"},
        "id": {"type": "string"},
    }
    oas = {
        **MIN_OAS30,
        "components": {
            "schemas": {
                "JSONSchemaProps": {
                    "type": "object",
                    "properties": props,
                }
            }
        },
    }
    oas_result = normalizer().normalize(make_input(oas, declared_format="openapi_3_0"))
    assert isinstance(oas_result, NormalizationSuccess)
    oas_body = json.loads(oas_result.spec.normalized_bytes.decode("utf-8"))
    assert oas_body["components"]["schemas"]["JSONSchemaProps"]["properties"] == props

    only_ref = {
        **MIN_OAS30,
        "components": {
            "schemas": {
                "OnlyRefProp": {
                    "type": "object",
                    "properties": {"$ref": {"type": "string"}},
                }
            }
        },
    }
    only_result = normalizer().normalize(
        make_input(only_ref, declared_format="openapi_3_0")
    )
    assert isinstance(only_result, NormalizationSuccess)

    swagger = copy.deepcopy(MIN_SWAGGER2)
    swagger["definitions"]["JSONSchemaProps"] = {
        "type": "object",
        "properties": props,
    }
    sw_result = normalizer().normalize(
        make_input(swagger, declared_format="swagger_2")
    )
    assert isinstance(sw_result, NormalizationSuccess)


def test_oversized_pointer_index_is_parse_error() -> None:
    companion = {"items": [{"type": "string"}]}
    huge_index = "9" * 4301
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": f"c.json#/items/{huge_index}"
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(
        make_input(
            doc,
            declared_format="openapi_3_0",
            referenced=(
                ReferencedContractDocument(
                    relative_path="c.json",
                    raw_bytes=(json.dumps(companion) + "\n").encode("utf-8"),
                ),
            ),
        )
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


@pytest.mark.parametrize(
    "extra_line",
    [
        "x-v: !!int abc",
        "x-v: !!float abc",
        "x-v: !!timestamp 2001-13-01",
        "x-v: !!timestamp garbage",
        "x-v: !!bool maybe",
        "x-v: !!int ''",
        f"x-v: {'9' * 4301}",
    ],
)
def test_malformed_yaml_scalar_is_parse_error(extra_line: str) -> None:
    payload = (
        "openapi: 3.0.3\n"
        "info:\n"
        "  title: t\n"
        "  version: '1'\n"
        "paths: {}\n"
        f"{extra_line}\n"
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_oversized_json_integer_is_parse_error() -> None:
    payload = (
        '{"openapi":"3.0.3","info":{"title":"t","version":"1"},'
        f'"paths":{{}},"x-v":{"9" * 4301}}}\n'
    )
    result = normalizer().normalize(
        make_input(payload, media_hint="json", declared_format="openapi_3_0")
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_malformed_yaml_companion_scalar_is_parse_error() -> None:
    companion = b"x-v: !!int abc\n"
    doc = {
        **MIN_OAS30,
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "bad.yaml"}
                                }
                            },
                        }
                    }
                }
            }
        },
    }
    result = normalizer().normalize(
        make_input(
            doc,
            declared_format="openapi_3_0",
            referenced=(
                ReferencedContractDocument(
                    relative_path="bad.yaml",
                    raw_bytes=companion,
                ),
            ),
        )
    )
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.PARSE_ERROR


def test_yaml12_scalars_match_json_fingerprint() -> None:
    """YAML 1.1 yes/NO/on/12:30/= must not diverge from JSON (ADR 0021 D2)."""
    yaml_payload = """
openapi: 3.0.3
info:
  title: t
  version: "1"
paths:
  /x:
    get:
      parameters:
        - name: country
          in: query
          schema:
            type: string
            enum: [DK, NO, SE]
            example: 12:30
        - name: flag
          in: query
          schema:
            type: string
            enum: [yes, no]
      responses:
        "200":
          description: ok
          content:
            application/json:
              schema:
                type: object
                required: [on]
                properties:
                  on:
                    type: string
                  off:
                    type: string
                  op:
                    type: string
                    enum: [=, <, ">"]
"""
    json_doc = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/x": {
                "get": {
                    "parameters": [
                        {
                            "name": "country",
                            "in": "query",
                            "schema": {
                                "type": "string",
                                "enum": ["DK", "NO", "SE"],
                                "example": "12:30",
                            },
                        },
                        {
                            "name": "flag",
                            "in": "query",
                            "schema": {
                                "type": "string",
                                "enum": ["yes", "no"],
                            },
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["on"],
                                        "properties": {
                                            "on": {"type": "string"},
                                            "off": {"type": "string"},
                                            "op": {
                                                "type": "string",
                                                "enum": ["=", "<", ">"],
                                            },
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
    yaml_result = normalizer().normalize(
        make_input(yaml_payload, media_hint="yaml", declared_format="openapi_3_0")
    )
    json_result = normalizer().normalize(
        make_input(json_doc, declared_format="openapi_3_0")
    )
    assert isinstance(yaml_result, NormalizationSuccess)
    assert isinstance(json_result, NormalizationSuccess)
    assert (
        yaml_result.spec.normalized_fingerprint
        == json_result.spec.normalized_fingerprint
    )
    body = json.loads(yaml_result.spec.normalized_bytes.decode("utf-8"))
    params = body["paths"]["/x"]["get"]["parameters"]
    assert params[0]["schema"]["enum"] == ["DK", "NO", "SE"]
    assert params[0]["schema"]["example"] == "12:30"
    assert params[1]["schema"]["enum"] == ["yes", "no"]
    schema = body["paths"]["/x"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["required"] == ["on"]
    assert "on" in schema["properties"]
    assert schema["properties"]["op"]["enum"] == ["=", "<", ">"]
