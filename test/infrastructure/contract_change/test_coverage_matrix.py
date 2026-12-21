"""Generated coverage matrix is the production source of truth."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from infrastructure.contract_change.category_map import _EXACT, change_category
from infrastructure.contract_change.coverage import coverage_status, covered_pairs
from infrastructure.contract_change import delta
from infrastructure.contract_change.delta import coverage_miss_for_specs
from infrastructure.contract_change.profile import COMPARISON_PROFILE_ID, COVERAGE_MATRIX_ID
from domain.contract_change.models import ChangeCategory

_MATRIX = Path(__file__).resolve().parents[3] / "infrastructure/contract_change/coverage_matrix.json"
_IDS = Path(__file__).resolve().parent / "changelog_check_ids.json"


def test_production_coverage_module_does_not_read_the_spike() -> None:
    root = Path(__file__).resolve().parents[3] / "infrastructure/contract_change"
    source = (root / "coverage.py").read_text(encoding="utf-8")
    generator = (root / "generate_coverage_matrix.py").read_text(encoding="utf-8")
    assert "735_api_contract_change" not in source
    assert "opaque_unreported_cases" not in source
    assert "735_api_contract_change" not in generator
    payload = json.loads(_MATRIX.read_text(encoding="utf-8"))
    assert payload.get("generator") == (
        "infrastructure/contract_change/generate_coverage_matrix.py"
    )
    assert payload["matrix_id"] == COVERAGE_MATRIX_ID
    assert payload["covered"]
    assert payload["unreported"]
    assert ("path", "added") in covered_pairs()


def test_unparseable_specs_are_a_coverage_miss() -> None:
    assert coverage_miss_for_specs(b"not-json", b"{}") is True


def test_unreported_changed_pair_is_a_coverage_miss() -> None:
    assert coverage_status("enum", "response_header_schema") == "unreported"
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
                                "headers": {
                                    "X-Test": {
                                        "schema": {
                                            "type": "string",
                                            "enum": ["a"],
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
    candidate = baseline.replace(b'"enum": ["a"]', b'"enum": ["a", "b"]')
    assert coverage_miss_for_specs(baseline, candidate) is True


def test_unknown_changed_pair_is_a_coverage_miss(monkeypatch) -> None:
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
                                        "schema": {"type": "string"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    candidate = baseline.replace(b'"type": "string"', b'"type": "integer"')
    assert coverage_status("type", "response_body_schema") == "covered"
    assert coverage_miss_for_specs(baseline, candidate) is False
    monkeypatch.setattr(
        "infrastructure.contract_change.delta.coverage_status",
        lambda keyword, location: "unknown",
    )
    assert coverage_miss_for_specs(baseline, candidate) is True


def test_min_items_change_is_emitted_for_coverage() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "post": {
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "x": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                                "minItems": 1,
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
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "post": {
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "x": {
                                                "type": "array",
                                                "items": {"type": "string"},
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
    status = coverage_status("minItems", "request_property")
    assert status in {"covered", "unreported"}
    assert coverage_miss_for_specs(baseline, candidate) is (status != "covered")


def _xml_pair(document: dict) -> tuple[bytes, bytes]:
    candidate = json.loads(json.dumps(document))
    schema = candidate
    for key in document["_xml_path"]:
        schema = schema[key]
    schema["xml"] = {"name": "value"}
    baseline = json.loads(json.dumps(document))
    baseline.pop("_xml_path")
    candidate.pop("_xml_path")
    return json.dumps(baseline).encode("utf-8"), json.dumps(candidate).encode("utf-8")


def test_unlisted_keyword_behind_component_refs_is_a_coverage_miss() -> None:
    cases = (
        {
            "_xml_path": [
                "components",
                "requestBodies",
                "B",
                "content",
                "application/json",
                "schema",
            ],
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "post": {
                        "requestBody": {"$ref": "#/components/requestBodies/B"},
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
            "components": {
                "requestBodies": {
                    "B": {
                        "content": {
                            "application/json": {"schema": {"type": "string"}}
                        }
                    }
                }
            },
        },
        {
            "_xml_path": ["components", "parameters", "Q", "schema"],
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "parameters": [{"$ref": "#/components/parameters/Q"}],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
            "components": {
                "parameters": {
                    "Q": {"name": "q", "in": "query", "schema": {"type": "string"}}
                }
            },
        },
        {
            "_xml_path": [
                "components",
                "pathItems",
                "P",
                "get",
                "responses",
                "200",
                "content",
                "application/json",
                "schema",
            ],
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {"/a": {"$ref": "#/components/pathItems/P"}},
            "components": {
                "pathItems": {
                    "P": {
                        "get": {
                            "responses": {
                                "200": {
                                    "description": "ok",
                                    "content": {
                                        "application/json": {
                                            "schema": {"type": "string"}
                                        }
                                    },
                                }
                            }
                        }
                    }
                }
            },
        },
        {
            "_xml_path": [
                "components",
                "responses",
                "R",
                "content",
                "application/json",
                "schema",
            ],
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {"get": {"responses": {"200": {"$ref": "#/components/responses/R"}}}}
            },
            "components": {
                "responses": {
                    "R": {
                        "description": "ok",
                        "content": {
                            "application/json": {"schema": {"type": "string"}}
                        },
                    }
                }
            },
        },
        {
            "_xml_path": ["components", "headers", "H", "schema"],
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "headers": {"X": {"$ref": "#/components/headers/H"}},
                            }
                        }
                    }
                }
            },
            "components": {"headers": {"H": {"schema": {"type": "string"}}}},
        },
    )
    for document in cases:
        baseline, candidate = _xml_pair(document)
        assert coverage_miss_for_specs(baseline, candidate) is True


def _response_object(*, extra: bool = False, required: bool = False) -> bytes:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"x": {"type": "string"}},
    }
    if extra:
        schema["properties"] = {
            "x": {"type": "string"},
            "y": {"type": "string"},
        }
        if required:
            schema["required"] = ["y"]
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
                                "content": {"application/json": {"schema": schema}},
                            }
                        }
                    }
                }
            },
        }
    ).encode("utf-8")


def test_common_property_and_combinator_pairs_are_listed() -> None:
    assert coverage_status("properties", "response_property") != "unknown"
    assert coverage_status("properties", "query_parameter_schema") != "unknown"
    assert coverage_status("oneOf", "body_root_schema") != "unknown"
    assert coverage_status("anyOf", "response_body_schema") != "unknown"
    assert coverage_status("allOf", "request_property") != "unknown"
    assert coverage_status("oneOf", "query_parameter_schema") == "unreported"
    assert coverage_status("anyOf", "query_parameter_schema") == "unreported"
    assert coverage_miss_for_specs(_response_object(), _response_object(extra=True)) is False
    assert (
        coverage_miss_for_specs(
            _response_object(), _response_object(extra=True, required=True)
        )
        is False
    )


def test_callback_description_only_change_is_not_a_coverage_miss() -> None:
    baseline = {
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
    candidate = json.loads(json.dumps(baseline))
    candidate["paths"]["/a"]["post"]["callbacks"]["cb"]["{$request.body#/url}"][
        "post"
    ]["responses"]["200"]["description"] = "okay"
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert (
        coverage_miss_for_specs(
            json.dumps(baseline).encode("utf-8"),
            json.dumps(candidate).encode("utf-8"),
        )
        is False
    )


def test_shared_ref_walk_keeps_each_schema_location() -> None:
    def spec(*, schema_type: str) -> bytes:
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "paths": {
                    "/a": {
                        "get": {
                            "parameters": [
                                {
                                    "name": "q",
                                    "in": "query",
                                    "schema": {"$ref": "#/components/schemas/Code"},
                                }
                            ],
                            "responses": {"200": {"description": "ok"}},
                        },
                        "post": {
                            "requestBody": {
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "$ref": "#/components/schemas/Code"
                                        }
                                    }
                                }
                            },
                            "responses": {"200": {"description": "ok"}},
                        },
                    }
                },
                "components": {"schemas": {"Code": {"type": schema_type}}},
            }
        ).encode("utf-8")

    pairs = set(
        delta._changed_pairs(
            json.loads(spec(schema_type="string")),
            json.loads(spec(schema_type="integer")),
        )
    )
    assert ("query_parameter_schema", "type") in pairs
    assert ("body_root_schema", "type") in pairs


def test_coverage_walk_limit_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(delta, "_VISIT_LIMIT", 0)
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
                                        "schema": {"type": "string"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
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
                                        "schema": {"type": "integer"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    assert coverage_miss_for_specs(baseline, candidate) is True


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


def test_large_generated_spec_stays_within_coverage_visit_budget() -> None:
    baseline = _large_unique_spec(operations=400, properties=30)
    candidate = _large_unique_spec(operations=400, properties=30, extra=True)
    assert coverage_miss_for_specs(baseline, candidate) is False


def test_callback_schema_change_is_a_coverage_miss() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "post": {
                        "callbacks": {
                            "cb": {
                                "{$request.body#/url}": {
                                    "post": {
                                        "responses": {
                                            "200": {"description": "ok"}
                                        }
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
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "post": {
                        "callbacks": {
                            "cb": {
                                "{$request.body#/url}": {
                                    "post": {
                                        "responses": {
                                            "200": {
                                                "description": "ok",
                                                "content": {
                                                    "application/json": {
                                                        "schema": {
                                                            "type": "string",
                                                            "xml": {"name": "value"},
                                                        }
                                                    }
                                                },
                                            }
                                        }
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
    assert coverage_status("changed", "callbacks") == "unknown"
    assert coverage_miss_for_specs(baseline, candidate) is True


def test_unlisted_keyword_on_real_documents_is_a_coverage_miss() -> None:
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
                                        "schema": {"type": "string"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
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
                                            "type": "string",
                                            "xml": {"name": "value"},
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
    assert coverage_status("xml", "response_body_schema") == "unknown"
    assert coverage_miss_for_specs(baseline, candidate) is True


def test_mapped_category_ids_exist_in_pinned_changelog() -> None:
    ids = {row["id"] for row in json.loads(_IDS.read_text(encoding="utf-8"))}
    missing = sorted(change_id for change_id in _EXACT if change_id not in ids)
    assert missing == []
    assert change_category("endpoint-added") is ChangeCategory.ENDPOINT_ADDED
    assert change_category("request-property-type-changed") is ChangeCategory.TYPE_FORMAT
    assert (
        change_category("request-property-became-required")
        is ChangeCategory.REQUIRED_OPTIONAL
    )
    assert (
        change_category("request-parameter-enum-value-removed")
        is ChangeCategory.PARAMETER_VALIDATION
    )
    assert (
        change_category("api-security-anonymous-access-removed")
        is ChangeCategory.AUTH_SECURITY
    )
    assert (
        change_category("response-required-property-removed")
        is ChangeCategory.FIELD_REMOVED
    )
    assert (
        change_category("request-property-enum-value-removed")
        is ChangeCategory.REQUEST_SCHEMA
    )
    assert (
        change_category("request-property-default-value-added")
        is ChangeCategory.REQUEST_SCHEMA
    )
    assert (
        change_category("request-property-min-length-set")
        is ChangeCategory.REQUEST_SCHEMA
    )
    rows = json.loads(_IDS.read_text(encoding="utf-8"))
    unknown = [
        row["id"]
        for row in rows
        if change_category(row["id"]) is ChangeCategory.UNKNOWN
    ]
    assert unknown == []
    mislabeled_fields = [
        row["id"]
        for row in rows
        if change_category(row["id"])
        in {ChangeCategory.FIELD_ADDED, ChangeCategory.FIELD_REMOVED}
        and (
            "enum" in row["id"]
            or "default-value" in row["id"]
            or "min-length" in row["id"]
        )
    ]
    assert mislabeled_fields == []
    assert "api-path-added" not in ids
    for change_id in (
        "request-property-type-changed",
        "request-property-became-required",
        "request-parameter-enum-value-removed",
        "api-security-anonymous-access-removed",
        "endpoint-added",
    ):
        assert change_id in ids


def test_profile_id_includes_normalizer_and_coverage() -> None:
    assert COMPARISON_PROFILE_ID.endswith("+normalizer.v1+opaque_unreported.v1")
    assert "mapper.v1+opaque.v1" in COMPARISON_PROFILE_ID


def _query_combinator_ref_spec(schema_name: str) -> bytes:
    return json.dumps(
        {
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
            },
            "components": {
                "schemas": {
                    "StatusV1": {"type": "string", "enum": ["a", "b", "c"]},
                    "StatusV2": {"type": "string", "enum": ["a", "b"]},
                    "StatusAlias": {"type": "string", "enum": ["a", "b", "c"]},
                }
            },
        }
    ).encode("utf-8")


def test_parameter_combinator_ref_retarget_is_a_coverage_miss() -> None:
    baseline = _query_combinator_ref_spec("StatusV1")
    candidate = json.loads(_query_combinator_ref_spec("StatusV2"))
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    candidate_raw = json.dumps(candidate).encode("utf-8")
    assert coverage_status("combinator.$ref", "query_parameter_schema") != "covered"
    assert coverage_miss_for_specs(baseline, candidate_raw) is True


def test_reordered_parameter_combinator_members_are_not_a_coverage_miss() -> None:
    baseline = _query_combinator_ref_spec("StatusV1")
    candidate = json.loads(baseline)
    members = candidate["paths"]["/a"]["get"]["parameters"][0]["schema"]["oneOf"]
    candidate["paths"]["/a"]["get"]["parameters"][0]["schema"]["oneOf"] = list(
        reversed(members)
    )
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert (
        coverage_miss_for_specs(baseline, json.dumps(candidate).encode("utf-8")) is False
    )


def test_alias_parameter_combinator_ref_with_same_content_is_not_a_coverage_miss() -> (
    None
):
    baseline = _query_combinator_ref_spec("StatusV1")
    candidate = json.loads(_query_combinator_ref_spec("StatusAlias"))
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert (
        coverage_miss_for_specs(baseline, json.dumps(candidate).encode("utf-8")) is False
    )


def test_server_description_and_extension_edits_are_not_a_coverage_miss() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "servers": [{"url": "https://a.example", "description": "Prod"}],
            "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
        }
    ).encode("utf-8")
    described = json.loads(baseline)
    described["servers"][0]["description"] = "Production"
    described["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    extended = json.loads(baseline)
    extended["servers"][0]["x-foo"] = "bar"
    extended["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    moved = json.loads(baseline)
    moved["servers"][0]["url"] = "https://b.example"
    moved["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert coverage_miss_for_specs(baseline, json.dumps(described).encode("utf-8")) is False
    assert coverage_miss_for_specs(baseline, json.dumps(extended).encode("utf-8")) is False
    assert coverage_miss_for_specs(baseline, json.dumps(moved).encode("utf-8")) is True


def _parameter_combinator_spec(
    *,
    location_in: str,
    member: dict,
    components: dict,
    extra: bool = False,
) -> bytes:
    name = "id" if location_in == "path" else "q"
    path = "/a/{id}" if location_in == "path" else "/a"
    parameter = {
        "name": name,
        "in": location_in,
        "schema": {"oneOf": [member, {"type": "boolean"}]},
    }
    if location_in == "path":
        parameter["required"] = True
    paths: dict[str, object] = {
        path: {
            "get": {
                "parameters": [parameter],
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
            "components": {"schemas": components},
        }
    ).encode("utf-8")


def test_edit_behind_unchanged_parameter_combinator_ref_is_a_coverage_miss() -> None:
    def _object(name: str) -> dict:
        return {"type": "object", "properties": {name: {"type": "string"}}}

    for location_in in ("query", "header", "path", "cookie"):
        baseline = _parameter_combinator_spec(
            location_in=location_in,
            member={"$ref": "#/components/schemas/Filter"},
            components={"Filter": {"oneOf": [_object("a"), _object("b"), _object("c")]}},
        )
        candidate = _parameter_combinator_spec(
            location_in=location_in,
            member={"$ref": "#/components/schemas/Filter"},
            components={"Filter": {"oneOf": [_object("a"), _object("b")]}},
            extra=True,
        )
        assert coverage_miss_for_specs(baseline, candidate) is True


def test_tighter_limit_behind_parameter_combinator_ref_is_a_coverage_miss() -> None:
    cases = (
        (
            "Name",
            {"type": "string", "maxLength": 20},
            {"type": "string", "maxLength": 5},
        ),
        (
            "Age",
            {"type": "integer", "minimum": 1},
            {"type": "integer", "minimum": 10},
        ),
        (
            "Tags",
            {"type": "array", "items": {"type": "string"}, "minItems": 1},
            {"type": "array", "items": {"type": "string"}, "minItems": 3},
        ),
    )
    for location_in in ("query", "header", "path", "cookie"):
        for schema_name, before, after in cases:
            baseline = _parameter_combinator_spec(
                location_in=location_in,
                member={"$ref": f"#/components/schemas/{schema_name}"},
                components={schema_name: before},
            )
            candidate = _parameter_combinator_spec(
                location_in=location_in,
                member={"$ref": f"#/components/schemas/{schema_name}"},
                components={schema_name: after},
                extra=True,
            )
            assert coverage_miss_for_specs(baseline, candidate) is True


def test_nested_ref_change_with_retargeted_combinator_member_is_a_coverage_miss() -> (
    None
):
    components_before = {
        "Status": {"type": "string", "enum": ["a", "b", "c"]},
        "FilterV1": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
        "FilterV2": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
    }
    components_after = {
        "Status": {"type": "string", "enum": ["a", "b"]},
        "FilterV1": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
        "FilterV2": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
    }
    for location_in in ("query", "header", "path", "cookie"):
        baseline = _parameter_combinator_spec(
            location_in=location_in,
            member={"$ref": "#/components/schemas/FilterV1"},
            components=components_before,
        )
        candidate = _parameter_combinator_spec(
            location_in=location_in,
            member={"$ref": "#/components/schemas/FilterV2"},
            components=components_after,
            extra=True,
        )
        assert coverage_miss_for_specs(baseline, candidate) is True


def test_text_named_property_narrowing_with_retargeted_combinator_ref_is_a_coverage_miss() -> (
    None
):
    for field in ("tags", "title"):
        components_before = {
            "FilterV1": {
                "type": "object",
                "properties": {field: {"type": "string", "enum": ["a", "b", "c"]}},
            },
            "FilterV2": {
                "type": "object",
                "properties": {field: {"type": "string", "enum": ["a", "b", "c"]}},
            },
        }
        components_after = {
            "FilterV1": {
                "type": "object",
                "properties": {field: {"type": "string", "enum": ["a", "b"]}},
            },
            "FilterV2": {
                "type": "object",
                "properties": {field: {"type": "string", "enum": ["a", "b"]}},
            },
        }
        for location_in in ("query", "header", "path", "cookie"):
            baseline = _parameter_combinator_spec(
                location_in=location_in,
                member={"$ref": "#/components/schemas/FilterV1"},
                components=components_before,
            )
            candidate = _parameter_combinator_spec(
                location_in=location_in,
                member={"$ref": "#/components/schemas/FilterV2"},
                components=components_after,
                extra=True,
            )
            assert coverage_miss_for_specs(baseline, candidate) is True


def test_alias_retarget_with_text_only_property_edits_is_not_a_coverage_miss() -> None:
    components = {
        "FilterV1": {
            "type": "object",
            "properties": {"tags": {"type": "string", "description": "old"}},
        },
        "FilterAlias": {
            "type": "object",
            "properties": {"tags": {"type": "string", "description": "new"}},
        },
    }
    baseline = _parameter_combinator_spec(
        location_in="query",
        member={"$ref": "#/components/schemas/FilterV1"},
        components=components,
    )
    candidate = _parameter_combinator_spec(
        location_in="query",
        member={"$ref": "#/components/schemas/FilterAlias"},
        components=components,
        extra=True,
    )
    assert coverage_miss_for_specs(baseline, candidate) is False


def test_text_named_callback_schema_change_is_a_coverage_miss() -> None:
    def spec(*, enum: list[str], extra: bool, description: str = "ok") -> bytes:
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
                                    "responses": {
                                        "200": {"description": description}
                                    },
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

    assert coverage_miss_for_specs(
        spec(enum=["a", "b", "c"], extra=False),
        spec(enum=["a", "b"], extra=True),
    ) is True
    assert coverage_miss_for_specs(
        spec(enum=["a", "b"], extra=False, description="old"),
        spec(enum=["a", "b"], extra=True, description="new"),
    ) is False


def test_text_named_callback_header_change_is_a_coverage_miss() -> None:
    def spec(*, enum: list[str], extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "post": {
                    "callbacks": {
                        "onEvent": {
                            "{$request.body#/url}": {
                                "post": {
                                    "responses": {
                                        "200": {
                                            "description": "ok",
                                            "headers": {
                                                "description": {
                                                    "schema": {
                                                        "type": "string",
                                                        "enum": enum,
                                                    }
                                                }
                                            },
                                        }
                                    }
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

    assert coverage_miss_for_specs(
        spec(enum=["a", "b", "c"], extra=False),
        spec(enum=["a", "b"], extra=True),
    ) is True


def test_text_named_server_variable_change_is_a_coverage_miss() -> None:
    def spec(*, default: str, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {"get": {"responses": {"200": {"description": "ok"}}}}
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "t", "version": "1"},
                "servers": [
                    {
                        "url": "https://{description}.example.test",
                        "variables": {"description": {"default": default}},
                    }
                ],
                "paths": paths,
            }
        ).encode("utf-8")

    assert coverage_miss_for_specs(
        spec(default="api", extra=False),
        spec(default="v2", extra=True),
    ) is True


def test_nested_alias_retarget_with_same_expanded_content_is_not_a_coverage_miss() -> (
    None
):
    components = {
        "Status": {"type": "string", "enum": ["a", "b", "c"]},
        "FilterV1": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
        "FilterAlias": {
            "type": "object",
            "properties": {"status": {"$ref": "#/components/schemas/Status"}},
        },
    }
    baseline = _parameter_combinator_spec(
        location_in="query",
        member={"$ref": "#/components/schemas/FilterV1"},
        components=components,
    )
    candidate = _parameter_combinator_spec(
        location_in="query",
        member={"$ref": "#/components/schemas/FilterAlias"},
        components=components,
        extra=True,
    )
    assert coverage_miss_for_specs(baseline, candidate) is False


def test_reordered_required_list_is_not_a_coverage_miss() -> None:
    baseline = json.dumps(
        {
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
                                    "properties": {
                                        "a": {"type": "string"},
                                        "b": {"type": "string"},
                                    },
                                    "required": ["a", "b"],
                                },
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    candidate = json.loads(baseline)
    candidate["paths"]["/a"]["get"]["parameters"][0]["schema"]["required"] = ["b", "a"]
    candidate["paths"]["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert (
        coverage_miss_for_specs(baseline, json.dumps(candidate).encode("utf-8")) is False
    )


def _nested_schema_keyword_spec(
    *,
    keyword: str,
    description: str,
    enum: list[str] | None = None,
    extra: bool = False,
) -> bytes:
    nested: dict[str, object] = {"type": "string", "description": description}
    if enum is not None:
        nested["enum"] = enum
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
        {
            "openapi": openapi,
            "info": {"title": "t", "version": "1"},
            "paths": paths,
        }
    ).encode("utf-8")


def test_nested_schema_keyword_description_edit_is_not_a_coverage_miss() -> None:
    for keyword in ("$defs", "patternProperties", "dependentSchemas", "definitions"):
        assert (
            coverage_miss_for_specs(
                _nested_schema_keyword_spec(keyword=keyword, description="old"),
                _nested_schema_keyword_spec(
                    keyword=keyword, description="new", extra=True
                ),
            )
            is False
        )


def test_pattern_properties_const_literal_title_key_change_is_a_coverage_miss() -> None:
    def spec(value: str, *, extra: bool) -> bytes:
        paths: dict[str, object] = {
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
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    assert coverage_miss_for_specs(spec("a", extra=False), spec("b", extra=True)) is True


def test_query_const_boolean_and_number_change_is_a_coverage_miss() -> None:
    def spec(value: object, *, extra: bool) -> bytes:
        paths: dict[str, object] = {
            "/a": {
                "get": {
                    "parameters": [
                        {"name": "q", "in": "query", "schema": {"const": value}}
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
        if extra:
            paths["/b"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        return json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "t", "version": "1"},
                "paths": paths,
            }
        ).encode("utf-8")

    assert coverage_miss_for_specs(spec(1, extra=False), spec(True, extra=True)) is True
    assert coverage_miss_for_specs(spec(1, extra=False), spec(1.0, extra=True)) is False


def test_nested_schema_keyword_enum_narrowing_is_a_coverage_miss() -> None:
    for keyword in ("$defs", "patternProperties", "dependentSchemas"):
        assert (
            coverage_miss_for_specs(
                _nested_schema_keyword_spec(
                    keyword=keyword, description="d", enum=["a", "b", "c"]
                ),
                _nested_schema_keyword_spec(
                    keyword=keyword, description="d", enum=["a", "b"], extra=True
                ),
            )
            is True
        )


def _request_schema_spec(schema: dict) -> bytes:
    return json.dumps(
        {
            "openapi": "3.0.3",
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
    ).encode("utf-8")


def test_required_change_without_declared_property_is_a_coverage_miss() -> None:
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
    one_of = {
        "oneOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name"]},
        ]
    }
    one_of_changed = {
        "oneOf": [
            {"type": "object", "required": ["email"]},
            {"type": "object", "required": ["name", "email"]},
        ]
    }
    mapped = {"type": "object", "additionalProperties": {"type": "string"}}
    mapped_required = {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "required": ["email"],
    }
    assert (
        coverage_miss_for_specs(
            _request_schema_spec(any_of), _request_schema_spec(any_of_changed)
        )
        is True
    )
    assert (
        coverage_miss_for_specs(
            _request_schema_spec(one_of), _request_schema_spec(one_of_changed)
        )
        is True
    )
    assert (
        coverage_miss_for_specs(
            _request_schema_spec(mapped), _request_schema_spec(mapped_required)
        )
        is True
    )
    response_required = json.dumps(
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
                                            "additionalProperties": {"type": "string"},
                                            "required": ["email"],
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
    response_optional = json.dumps(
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
                                            "additionalProperties": {"type": "string"},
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
    assert coverage_miss_for_specs(response_required, response_optional) is True


def _webhook_spec(*, webhooks: dict, extra: bool = False, paths: dict | None = None) -> bytes:
    document_paths = {
        "/keep": {"get": {"responses": {"200": {"description": "ok"}}}},
    }
    if paths:
        document_paths.update(paths)
    if extra:
        document_paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": document_paths,
            "webhooks": webhooks,
        }
    ).encode("utf-8")


def test_webhook_undeclared_required_and_parameter_changes_are_coverage_misses() -> None:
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

    def response(schema: dict) -> dict:
        return {
            "item": {
                "post": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {"application/json": {"schema": schema}},
                        }
                    }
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

    mapped_base = json.loads(_webhook_spec(webhooks=body(mapped_required)).decode())
    mapped_cand = json.loads(_webhook_spec(webhooks=body(mapped), extra=True).decode())
    any_base = json.loads(_webhook_spec(webhooks=body(any_of)).decode())
    any_cand = json.loads(_webhook_spec(webhooks=body(any_of_changed), extra=True).decode())
    response_base = json.loads(_webhook_spec(webhooks=response(mapped_required)).decode())
    response_cand = json.loads(
        _webhook_spec(webhooks=response(mapped), extra=True).decode()
    )
    param_base = json.loads(_webhook_spec(webhooks=param("V1")).decode())
    param_cand = json.loads(_webhook_spec(webhooks=param("V2"), extra=True).decode())
    for document in (param_base, param_cand):
        document["components"] = {
            "schemas": {
                "V1": {"type": "string", "enum": ["a"]},
                "V2": {"type": "string", "enum": ["a", "b"]},
            }
        }
    ref_base = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {"/keep": {"get": {"responses": {"200": {"description": "ok"}}}}},
        "webhooks": {"item": {"$ref": "#/components/pathItems/Hook"}},
        "components": {
            "pathItems": {
                "Hook": {
                    "post": {
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Body"}
                                }
                            }
                        },
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
            "schemas": {"Body": mapped_required},
        },
    }
    ref_cand = json.loads(json.dumps(ref_base))
    ref_cand["paths"]["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    ref_cand["components"]["schemas"]["Body"] = mapped
    described = body({"type": "object", "properties": {"email": {"type": "string"}}})
    described_after = json.loads(json.dumps(described))
    described_after["item"]["post"]["requestBody"]["content"]["application/json"][
        "schema"
    ]["description"] = "note"

    assert coverage_miss_for_specs(
        json.dumps(mapped_base).encode("utf-8"), json.dumps(mapped_cand).encode("utf-8")
    )
    assert coverage_miss_for_specs(
        json.dumps(any_base).encode("utf-8"), json.dumps(any_cand).encode("utf-8")
    )
    assert coverage_miss_for_specs(
        json.dumps(response_base).encode("utf-8"),
        json.dumps(response_cand).encode("utf-8"),
    )
    assert coverage_miss_for_specs(
        json.dumps(param_base).encode("utf-8"), json.dumps(param_cand).encode("utf-8")
    )
    assert coverage_miss_for_specs(
        json.dumps(ref_base).encode("utf-8"), json.dumps(ref_cand).encode("utf-8")
    )
    assert (
        coverage_miss_for_specs(
            _webhook_spec(webhooks=described),
            _webhook_spec(webhooks=described_after),
        )
        is False
    )


def _pet_discriminator_spec(
    *,
    mapping: bool,
    bark_type: str = "string",
    bark_required: bool = True,
    extra: bool = False,
    request: bool = False,
    webhook: bool = False,
    puppy_wag: str | None = None,
    collar_type: str | None = None,
    drop_dog: bool = False,
) -> bytes:
    pet: dict[str, object] = {
        "type": "object",
        "required": ["petType", "name"],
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
    dog_properties: dict[str, object] = {"bark": {"type": bark_type}}
    if collar_type is not None:
        dog_properties["collar"] = {"$ref": "#/components/schemas/Collar"}
    dog_object: dict[str, object] = {
        "type": "object",
        "properties": dog_properties,
    }
    if bark_required:
        dog_object["required"] = ["bark"]
    operation: dict[str, object]
    if request:
        operation = {
            "requestBody": {
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}
                }
            },
            "responses": {"200": {"description": "ok"}},
        }
        path_item = {"post": operation}
    else:
        operation = {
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
        path_item = {"get": operation}
    paths: dict[str, object] = {"/pets": path_item}
    document: dict[str, object] = {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": paths,
        "components": {
            "schemas": {
                "Pet": pet,
                "Dog": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Pet"},
                        dog_object,
                    ]
                },
            }
        },
    }
    schemas = document["components"]["schemas"]  # type: ignore[index]
    if drop_dog:
        del schemas["Dog"]  # type: ignore[attr-defined]
    if puppy_wag is not None:
        schemas["Puppy"] = {  # type: ignore[index]
            "allOf": [
                {"$ref": "#/components/schemas/Dog"},
                {
                    "type": "object",
                    "properties": {"wag": {"type": puppy_wag}},
                },
            ]
        }
    if collar_type is not None:
        schemas["Collar"] = {  # type: ignore[index]
            "type": "object",
            "properties": {"size": {"type": collar_type}},
        }
    if webhook:
        document["paths"] = {
            "/keep": {"get": {"responses": {"200": {"description": "ok"}}}}
        }
        document["webhooks"] = {"pets": path_item}
    if extra:
        paths = dict(document["paths"])  # type: ignore[arg-type]
        paths["/next"] = {"get": {"responses": {"200": {"description": "ok"}}}}
        document["paths"] = paths
    return json.dumps(document).encode("utf-8")


def test_discriminator_subtype_changes_are_coverage_misses() -> None:
    for mapping in (True, False):
        assert coverage_miss_for_specs(
            _pet_discriminator_spec(mapping=mapping),
            _pet_discriminator_spec(mapping=mapping, bark_type="integer", extra=True),
        )
        assert coverage_miss_for_specs(
            _pet_discriminator_spec(mapping=mapping),
            _pet_discriminator_spec(mapping=mapping, bark_required=False, extra=True),
        )
    assert coverage_miss_for_specs(
        _pet_discriminator_spec(mapping=True, request=True),
        _pet_discriminator_spec(
            mapping=True, request=True, bark_type="integer", extra=True
        ),
    )
    assert coverage_miss_for_specs(
        _pet_discriminator_spec(mapping=True, webhook=True),
        _pet_discriminator_spec(
            mapping=True, webhook=True, bark_type="integer", extra=True
        ),
    )
    assert coverage_miss_for_specs(
        _pet_discriminator_spec(mapping=True, puppy_wag="string"),
        _pet_discriminator_spec(mapping=True, puppy_wag="integer", extra=True),
    )
    assert coverage_miss_for_specs(
        _pet_discriminator_spec(mapping=True, collar_type="string"),
        _pet_discriminator_spec(mapping=True, collar_type="integer", extra=True),
    )
    assert coverage_miss_for_specs(
        _pet_discriminator_spec(mapping=True),
        _pet_discriminator_spec(mapping=True, drop_dog=True, extra=True),
    )


def _discriminator_variant_spec(kind: str, *, bark_type: str = "string", extra: bool = False) -> bytes:
    dog: dict[str, object] = {
        "allOf": [
            {"$ref": "#/components/schemas/Pet"},
            {"type": "object", "properties": {"bark": {"type": bark_type}}},
        ]
    }
    pet: dict[str, object] = {
        "type": "object",
        "properties": {"petType": {"type": "string"}, "name": {"type": "string"}},
        "discriminator": {"propertyName": "petType"},
    }
    schemas: dict[str, object] = {"Pet": pet, "Dog": dog}
    response_schema: dict[str, object] = {"$ref": "#/components/schemas/Pet"}
    if kind == "subtype_discriminator":
        dog["discriminator"] = {"propertyName": "breed"}
    elif kind == "parent_allof_discriminator":
        schemas["Pet"] = {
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
    elif kind == "plain_mapping":
        pet["discriminator"] = {
            "propertyName": "petType",
            "mapping": {"dog": "Dog"},
        }
        schemas["Dog"] = {"type": "object", "properties": {"bark": {"type": bark_type}}}
    elif kind == "inline_response":
        schemas = {
            "Dog": {"type": "object", "properties": {"bark": {"type": bark_type}}}
        }
        response_schema = {
            "type": "object",
            "properties": {"petType": {"type": "string"}},
            "discriminator": {
                "propertyName": "petType",
                "mapping": {"dog": "#/components/schemas/Dog"},
            },
        }
    elif kind == "inline_property":
        schemas = {
            "Dog": {"type": "object", "properties": {"bark": {"type": bark_type}}}
        }
        response_schema = {
            "type": "object",
            "properties": {
                "pet": {
                    "type": "object",
                    "properties": {"petType": {"type": "string"}},
                    "discriminator": {
                        "propertyName": "petType",
                        "mapping": {"dog": "#/components/schemas/Dog"},
                    },
                }
            },
        }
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


def test_nested_and_inline_discriminator_subtype_changes_are_coverage_misses() -> None:
    for kind in (
        "subtype_discriminator",
        "parent_allof_discriminator",
        "plain_mapping",
        "inline_response",
        "inline_property",
    ):
        assert coverage_miss_for_specs(
            _discriminator_variant_spec(kind),
            _discriminator_variant_spec(kind, bark_type="integer", extra=True),
        )


def _safe_discriminator_spec(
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
    pet: dict[str, object]
    dog: dict[str, object]
    schemas: dict[str, object]
    if oneof:
        pet = {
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
        }
        dog = {
            "type": "object",
            "properties": {
                "petType": {"type": "string"},
                "bark": {"type": bark_type},
            },
        }
        if optional_dog:
            dog["properties"]["nick"] = {"type": "string"}  # type: ignore[index]
        schemas = {
            "Pet": pet,
            "Dog": dog,
            "Cat": {
                "type": "object",
                "properties": {"petType": {"type": "string"}, "meow": {"type": "string"}},
            },
        }
    else:
        pet = {
            "type": "object",
            "properties": {"petType": {"type": "string"}, "name": {"type": "string"}},
            "discriminator": {"propertyName": "petType"},
        }
        if optional_pet:
            pet["properties"]["nick"] = {"type": "string"}  # type: ignore[index]
        dog_props: dict[str, object] = {"bark": {"type": bark_type}}
        if shared_collar:
            dog_props["collar"] = {"$ref": "#/components/schemas/Collar"}
        dog = {
            "allOf": [
                {"$ref": "#/components/schemas/Pet"},
                {"type": "object", "properties": dog_props},
            ]
        }
        if dog_extension:
            dog["x-note"] = "n"
        schemas = {"Pet": pet, "Dog": dog}
        if add_cat:
            schemas["Cat"] = {
                "allOf": [
                    {"$ref": "#/components/schemas/Pet"},
                    {"type": "object", "properties": {"meow": {"type": "string"}}},
                ]
            }
        if shared_collar:
            collar: dict[str, object] = {
                "type": "object",
                "properties": {"size": {"type": "string"}},
            }
            if optional_collar:
                collar["properties"]["color"] = {"type": "string"}  # type: ignore[index]
            schemas["Collar"] = collar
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
    operation: dict[str, object]
    if request:
        operation = {
            "requestBody": {
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}
                }
            },
            "responses": {"200": {"description": "ok"}},
        }
        path_item = {"post": operation}
    else:
        operation = {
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
        path_item = {"get": operation}
    paths: dict[str, object] = {"/pets": path_item}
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


def test_safe_discriminator_changes_are_not_coverage_misses() -> None:
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(),
            _safe_discriminator_spec(optional_pet=True, extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(oneof=True),
            _safe_discriminator_spec(oneof=True, optional_dog=True, extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(request=True),
            _safe_discriminator_spec(request=True, optional_pet=True, extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(shared_collar=True),
            _safe_discriminator_spec(
                shared_collar=True, optional_collar=True, extra=True
            ),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(),
            _safe_discriminator_spec(add_cat=True, extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(),
            _safe_discriminator_spec(dog_extension=True, extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(subtypes=800),
            _safe_discriminator_spec(subtypes=800, extra=True),
        )
        is False
    )
    assert coverage_miss_for_specs(
        _safe_discriminator_spec(request_dog=True),
        _safe_discriminator_spec(request_dog=True, bark_type="integer", extra=True),
    )


def _components_only_spec(
    *,
    version: str,
    id_type: str = "string",
    drop_total: bool = False,
    openapi: str = "3.1.0",
    paths: dict | None = None,
) -> bytes:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"id": {"type": id_type}, "total": {"type": "number"}},
    }
    if drop_total:
        properties = dict(schema["properties"])  # type: ignore[arg-type]
        del properties["total"]
        schema["properties"] = properties
    document: dict[str, object] = {
        "openapi": openapi,
        "info": {"title": "t", "version": version},
        "components": {"schemas": {"Order": schema}},
    }
    if paths is not None:
        document["paths"] = paths
    return json.dumps(document).encode("utf-8")


def test_components_only_schema_changes_are_coverage_misses() -> None:
    assert coverage_miss_for_specs(
        _components_only_spec(version="1.0.0"),
        _components_only_spec(version="1.1.0", id_type="integer"),
    )
    assert coverage_miss_for_specs(
        _components_only_spec(version="1.0.0"),
        _components_only_spec(version="1.1.0", drop_total=True),
    )
    assert coverage_miss_for_specs(
        _components_only_spec(version="1.0.0", paths={}),
        _components_only_spec(version="1.1.0", id_type="integer", paths={}),
    )
    assert coverage_miss_for_specs(
        _components_only_spec(version="1.0.0", openapi="3.0.3", paths={}),
        _components_only_spec(
            version="1.1.0", id_type="integer", openapi="3.0.3", paths={}
        ),
    )
    assert (
        coverage_miss_for_specs(
            _components_only_spec(version="1.0.0"),
            _components_only_spec(version="1.1.0"),
        )
        is False
    )


def _components_only_section_spec(
    section: str, *, version: str, mutate: bool = False
) -> bytes:
    components: dict[str, object]
    if section == "parameters":
        parameter: dict[str, object] = {
            "name": "q",
            "in": "query",
            "schema": {"type": "integer" if mutate else "string"},
        }
        components = {"parameters": {"Q": parameter}}
    elif section == "parameter_required":
        parameter = {"name": "q", "in": "query", "schema": {"type": "string"}}
        if mutate:
            parameter["required"] = True
        components = {"parameters": {"Q": parameter}}
    elif section == "parameter_removed":
        components = (
            {"parameters": {}}
            if mutate
            else {
                "parameters": {
                    "Q": {"name": "q", "in": "query", "schema": {"type": "string"}}
                }
            }
        )
    elif section == "responses":
        components = {
            "responses": {
                "R": {
                    "description": "ok",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "integer" if mutate else "string"}
                                },
                            }
                        }
                    },
                }
            }
        }
    elif section == "requestBodies":
        components = {
            "requestBodies": {
                "B": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "integer" if mutate else "string"}
                                },
                            }
                        }
                    }
                }
            }
        }
    elif section == "headers":
        components = {
            "headers": {"H": {"schema": {"type": "integer" if mutate else "string"}}}
        }
    elif section == "pathItems":
        components = {
            "pathItems": {
                "P": {
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {"type": "integer" if mutate else "string"},
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            }
        }
    else:
        raise AssertionError(section)
    return json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": version},
            "components": components,
        }
    ).encode("utf-8")


def test_components_only_non_schema_changes_are_coverage_misses() -> None:
    for section in (
        "parameters",
        "parameter_required",
        "parameter_removed",
        "responses",
        "requestBodies",
        "headers",
        "pathItems",
    ):
        assert coverage_miss_for_specs(
            _components_only_section_spec(section, version="1.0.0"),
            _components_only_section_spec(section, version="1.1.0", mutate=True),
        )
    assert (
        coverage_miss_for_specs(
            _components_only_section_spec("parameters", version="1.0.0"),
            _components_only_section_spec("parameters", version="1.1.0"),
        )
        is False
    )


def test_required_change_declared_on_schema_or_allof_is_not_a_coverage_miss() -> None:
    declared = {"type": "object", "properties": {"email": {"type": "string"}}}
    declared_required = {
        "type": "object",
        "properties": {"email": {"type": "string"}},
        "required": ["email"],
    }
    allof = {"allOf": [{"type": "object", "properties": {"email": {"type": "string"}}}]}
    allof_required = {
        "allOf": [{"type": "object", "properties": {"email": {"type": "string"}}}],
        "required": ["email"],
    }
    assert (
        coverage_miss_for_specs(
            _request_schema_spec(declared), _request_schema_spec(declared_required)
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _request_schema_spec(allof), _request_schema_spec(allof_required)
        )
        is False
    )


def _shared_required_schema_docs(*, two_operations: bool, candidate: bool) -> bytes:
    needs = {"type": "object", "required": ["name", "email"] if candidate else ["name"]}
    account = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "email": {"type": "string"}},
        "required": ["name", "email"],
    }
    declared = {
        "allOf": [
            {"$ref": "#/components/schemas/Account"},
            {"$ref": "#/components/schemas/Needs"},
        ]
    }
    undeclared = {
        "anyOf": [
            {"$ref": "#/components/schemas/Needs"},
            {"type": "object", "required": ["phone"]},
        ]
    }
    if two_operations:
        paths = {
            "/account": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": declared}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
            "/contact": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": undeclared}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
        }
    else:
        paths = {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "account": declared,
                                        "contact": undeclared,
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": {"Account": account, "Needs": needs}},
        }
    ).encode("utf-8")


def test_shared_required_schema_undeclared_use_is_a_coverage_miss() -> None:
    script = (
        "import json,sys\n"
        "from infrastructure.contract_change.delta import coverage_miss_for_specs\n"
        "baseline, candidate = json.loads(sys.stdin.read())\n"
        "print(coverage_miss_for_specs(baseline.encode(), candidate.encode()))\n"
    )
    root = Path(__file__).resolve().parents[3]
    for two_operations in (False, True):
        payload = json.dumps(
            [
                _shared_required_schema_docs(
                    two_operations=two_operations, candidate=False
                ).decode("utf-8"),
                _shared_required_schema_docs(
                    two_operations=two_operations, candidate=True
                ).decode("utf-8"),
            ]
        )
        for seed in ("0", "1", "2", "3", "4", "5"):
            env = os.environ.copy()
            env["PYTHONHASHSEED"] = seed
            env["PYTHONPATH"] = str(root)
            completed = subprocess.run(
                [sys.executable, "-c", script],
                input=payload,
                capture_output=True,
                text=True,
                check=False,
                cwd=root,
                env=env,
            )
            assert completed.returncode == 0, completed.stderr
            assert completed.stdout.strip() == "True"


def _wrapped_parent_request_subtype_spec(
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
    schemas: dict[str, object]
    response_schema: dict[str, object]
    request_path: str
    request_schema: str
    if kind == "envelope":
        schemas = {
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
            "Dog": {
                "allOf": [
                    {"$ref": "#/components/schemas/Pet"},
                    dog_member,
                ]
            },
        }
        response_schema = {"$ref": "#/components/schemas/Envelope"}
        request_path = "/dogs"
        request_schema = "Dog"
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
            "Puppy": {
                "allOf": [
                    {"$ref": "#/components/schemas/Dog"},
                    puppy_member,
                ]
            },
        }
        response_schema = {
            "type": "array",
            "items": {"$ref": "#/components/schemas/Pet"},
        }
        request_path = "/puppies"
        request_schema = "Puppy"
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
        request_schema = "Dog"
    else:
        raise AssertionError(kind)
    paths: dict[str, object] = {
        "/pets": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {"schema": response_schema}
                        },
                    }
                }
            }
        },
        request_path: {
            "post": {
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "$ref": f"#/components/schemas/{request_schema}"
                            }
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


def test_wrapped_and_nested_discriminator_request_use_is_a_coverage_miss() -> None:
    for kind in ("envelope", "grandchild", "mapping"):
        assert coverage_miss_for_specs(
            _wrapped_parent_request_subtype_spec(kind),
            _wrapped_parent_request_subtype_spec(kind, optional=True, extra=True),
        )


def _array_mapping_spec(*, optional_dog: bool = False, extra: bool = False) -> bytes:
    dog_props: dict[str, object] = {
        "petType": {"type": "string"},
        "bark": {"type": "string"},
    }
    if optional_dog:
        dog_props["nick"] = {"type": "string"}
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
    ).encode("utf-8")


def test_array_mapping_optional_subtype_field_is_not_a_coverage_miss() -> None:
    assert (
        coverage_miss_for_specs(
            _array_mapping_spec(),
            _array_mapping_spec(optional_dog=True, extra=True),
        )
        is False
    )


def test_four_hundred_discriminator_subtypes_endpoint_only_is_not_a_coverage_miss() -> (
    None
):
    assert (
        coverage_miss_for_specs(
            _safe_discriminator_spec(subtypes=400),
            _safe_discriminator_spec(subtypes=400, extra=True),
        )
        is False
    )


def _linked_operations_spec(
    *,
    extra: bool = False,
    discriminate: bool = False,
    count: int = 300,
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


def test_linked_operations_endpoint_only_is_not_a_coverage_miss() -> None:
    assert (
        coverage_miss_for_specs(
            _linked_operations_spec(),
            _linked_operations_spec(extra=True),
        )
        is False
    )
    assert (
        coverage_miss_for_specs(
            _linked_operations_spec(discriminate=True),
            _linked_operations_spec(discriminate=True, extra=True),
        )
        is False
    )


def _removed_reached_subtype_spec(
    *, rename_cat: bool = False, bark_type: str = "string"
) -> bytes:
    schemas: dict[str, object] = {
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
                    "properties": {"bark": {"type": bark_type}},
                },
            ]
        },
    }
    if rename_cat:
        schemas["Kitty"] = {
            "allOf": [
                {"$ref": "#/components/schemas/Pet"},
                {"type": "object", "properties": {"meow": {"type": "string"}}},
            ]
        }
        cat_ref = "#/components/schemas/Kitty"
    else:
        schemas["Cat"] = {
            "allOf": [
                {"$ref": "#/components/schemas/Pet"},
                {"type": "object", "properties": {"meow": {"type": "string"}}},
            ]
        }
        cat_ref = "#/components/schemas/Cat"
    return json.dumps(
        {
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
                                            "$ref": "#/components/schemas/Pet"
                                        }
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
                                        "schema": {"$ref": cat_ref}
                                    }
                                },
                            }
                        }
                    }
                },
            },
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")


def test_removed_reached_subtype_does_not_hide_other_subtype_misses() -> None:
    script = (
        "import json,sys\n"
        "from infrastructure.contract_change.delta import coverage_miss_for_specs\n"
        "baseline, candidate = json.loads(sys.stdin.read())\n"
        "print(coverage_miss_for_specs(baseline.encode(), candidate.encode()))\n"
    )
    root = Path(__file__).resolve().parents[3]
    payload = json.dumps(
        [
            _removed_reached_subtype_spec().decode("utf-8"),
            _removed_reached_subtype_spec(
                rename_cat=True, bark_type="integer"
            ).decode("utf-8"),
        ]
    )
    for seed in ("0", "1", "2", "3", "4", "5", "6", "7"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONPATH"] = str(root)
        completed = subprocess.run(
            [sys.executable, "-c", script],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
            cwd=root,
            env=env,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "True"


def test_components_compare_when_baseline_has_no_operations() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "components": {
                "schemas": {
                    "X": {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    changed = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "2"},
            "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "components": {
                "schemas": {
                    "X": {
                        "type": "object",
                        "properties": {"a": {"type": "integer"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    added_path_only = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "components": {
                "schemas": {
                    "X": {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    empty_paths = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {},
            "components": {
                "parameters": {
                    "Q": {
                        "name": "q",
                        "in": "query",
                        "schema": {"type": "string"},
                    }
                }
            },
        }
    ).encode("utf-8")
    changed_parameter = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "2"},
            "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "components": {
                "parameters": {
                    "Q": {
                        "name": "q",
                        "in": "query",
                        "schema": {"type": "integer"},
                    }
                }
            },
        }
    ).encode("utf-8")
    assert coverage_miss_for_specs(baseline, changed)
    assert coverage_miss_for_specs(empty_paths, changed_parameter)
    assert coverage_miss_for_specs(baseline, added_path_only) is False
