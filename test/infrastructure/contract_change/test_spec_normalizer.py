"""Offline SpecificationNormalizer regression suite (#736)."""

from __future__ import annotations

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
