#!/usr/bin/env python3
"""Mode 2 private OpenAPI evaluation with controlled candidate revisions.

Preserves original specifications. Records expected labels before oasdiff.
Writes private artifacts under a Gitignored path. Does not print spec bodies.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Callable

import yaml
from openapi_spec_validator import validate

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from domain.contract_change.models import (  # noqa: E402
    ContractDocumentInput,
    ContractDocumentProvenance,
    NormalizationFailure,
    fingerprint_contract_document,
)
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer  # noqa: E402
from poc.config_d.runtime import (  # noqa: E402
    EVAL_WORKSPACE_UUID,
    _EvalProjects,
    _media_hint,
    require_oasdiff_runtime,
)
from application.contract_change.access import TrustedWorkspaceAuthorizer  # noqa: E402
from application.contract_change.compare import (  # noqa: E402
    CompareAndPersistContractChange,
    CompareContractChangeRequest,
)
from application.contract_change.revisions import (  # noqa: E402
    IngestContractRevision,
    IngestContractRevisionRequest,
)
from domain.auth.principal import Principal  # noqa: E402
from domain.project.access import ProjectAccessCaller  # noqa: E402
from infrastructure.contract_change.oasdiff_change_source import (  # noqa: E402
    OasdiffContractChangeSource,
)
from infrastructure.contract_change.profile import PRODUCTION_PROFILE  # noqa: E402
from infrastructure.contract_change.runner import OfflineOasdiffRunner  # noqa: E402
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore  # noqa: E402
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore  # noqa: E402
import tempfile  # noqa: E402

RAW_DIR = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "raw"
OUT_DIR = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "real_api_controlled_changes"
PUBLIC_SUMMARY = SPIKE_EVAL / ".run" / "phase3" / "t50u" / "real_api_controlled_changes_summary.json"


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _dump(document: dict[str, Any]) -> bytes:
    return yaml.safe_dump(document, sort_keys=False).encode("utf-8")


def _valid(document: dict[str, Any]) -> tuple[bool, str]:
    try:
        validate(document)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc).splitlines()[0][:200]
    return True, ""


def _product_ok(raw: bytes) -> bool:
    result = OfflineSpecificationNormalizer().normalize(
        ContractDocumentInput(
            raw_bytes=raw,
            media_hint="yaml",
            declared_format="unknown",
            content_fingerprint=fingerprint_contract_document(raw, ()),
            provenance=ContractDocumentProvenance(source_kind="synthetic_fixture"),
            referenced_documents=(),
        )
    )
    return not isinstance(result, NormalizationFailure)


def _first_path(document: dict[str, Any]) -> str | None:
    paths = document.get("paths")
    if not isinstance(paths, dict) or not paths:
        return None
    return next(iter(paths))


def _first_operation(document: dict[str, Any], path: str) -> tuple[str, dict[str, Any]] | None:
    item = (document.get("paths") or {}).get(path)
    if not isinstance(item, dict):
        return None
    for method in ("get", "post", "put", "patch", "delete"):
        op = item.get(method)
        if isinstance(op, dict):
            return method, op
    return None


def _first_schema_name(document: dict[str, Any]) -> str | None:
    schemas = ((document.get("components") or {}).get("schemas") or {})
    if isinstance(schemas, dict) and schemas:
        return next(iter(schemas))
    return None


def _first_enum_property(document: dict[str, Any]) -> tuple[str, str] | None:
    schemas = ((document.get("components") or {}).get("schemas") or {})
    if not isinstance(schemas, dict):
        return None
    for name, schema in schemas.items():
        if not isinstance(schema, dict):
            continue
        props = schema.get("properties") or {}
        if not isinstance(props, dict):
            continue
        for prop, spec in props.items():
            if isinstance(spec, dict) and isinstance(spec.get("enum"), list) and len(spec["enum"]) >= 2:
                return str(name), str(prop)
    return None


def _mutations(alias: str) -> list[dict[str, Any]]:
    return [
        {
            "scenario_id": f"{alias}-add-optional-path",
            "expected_breaking": False,
            "category": "endpoint_addition",
            "apply": _add_optional_path,
        },
        {
            "scenario_id": f"{alias}-remove-path",
            "expected_breaking": True,
            "category": "endpoint_removal",
            "apply": _remove_path,
        },
        {
            "scenario_id": f"{alias}-add-optional-query-param",
            "expected_breaking": False,
            "category": "optional_parameter_addition",
            "apply": _add_optional_query,
        },
        {
            "scenario_id": f"{alias}-add-required-query-param",
            "expected_breaking": True,
            "category": "required_parameter_addition",
            "apply": _add_required_query,
        },
        {
            "scenario_id": f"{alias}-remove-query-param",
            "expected_breaking": True,
            "category": "parameter_removal",
            "apply": _remove_query_param,
        },
        {
            "scenario_id": f"{alias}-add-optional-schema-property",
            "expected_breaking": False,
            "category": "optional_property_addition",
            "apply": _add_optional_property,
        },
        {
            "scenario_id": f"{alias}-add-required-schema-property",
            "expected_breaking": True,
            "category": "required_property_addition",
            "apply": _add_required_property,
        },
        {
            "scenario_id": f"{alias}-remove-schema",
            "expected_breaking": True,
            "category": "schema_removal",
            "apply": _remove_schema,
        },
        {
            "scenario_id": f"{alias}-change-property-type",
            "expected_breaking": True,
            "category": "type_change",
            "apply": _change_property_type,
        },
        {
            "scenario_id": f"{alias}-restrict-enum",
            "expected_breaking": True,
            "category": "enum_restriction",
            "apply": _restrict_enum,
        },
        {
            "scenario_id": f"{alias}-add-enum-value",
            "expected_breaking": False,
            "category": "enum_addition",
            "apply": _add_enum_value,
        },
        {
            "scenario_id": f"{alias}-description-only",
            "expected_breaking": False,
            "category": "documentation_only",
            "apply": _description_only,
        },
        {
            "scenario_id": f"{alias}-add-security-scheme",
            "expected_breaking": False,
            "category": "security_scheme_addition",
            "apply": _add_security_scheme,
        },
        {
            "scenario_id": f"{alias}-require-security",
            "expected_breaking": True,
            "category": "authentication_requirement",
            "apply": _require_security,
        },
        {
            "scenario_id": f"{alias}-remove-response-200",
            "expected_breaking": True,
            "category": "response_schema_change",
            "apply": _remove_success_response,
        },
        {
            "scenario_id": f"{alias}-add-optional-header",
            "expected_breaking": False,
            "category": "optional_parameter_addition",
            "apply": _add_optional_header,
        },
        {
            "scenario_id": f"{alias}-add-required-header",
            "expected_breaking": True,
            "category": "required_parameter_addition",
            "apply": _add_required_header,
        },
        {
            "scenario_id": f"{alias}-deprecate-operation",
            "expected_breaking": False,
            "category": "backward_compatible_addition",
            "apply": _deprecate_operation,
        },
        {
            "scenario_id": f"{alias}-add-error-response",
            "expected_breaking": False,
            "category": "backward_compatible_addition",
            "apply": _add_error_response,
        },
    ]


def _add_optional_path(document: dict[str, Any]) -> dict[str, Any] | None:
    paths = document.setdefault("paths", {})
    if not isinstance(paths, dict):
        return None
    path = "/kernector-eval/optional-probe"
    if path in paths:
        return None
    paths[path] = {"get": {"responses": {"200": {"description": "ok"}}}}
    return document


def _remove_path(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    del document["paths"][path]
    return document


def _add_optional_query(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    params = op.setdefault("parameters", [])
    if not isinstance(params, list):
        return None
    params.append(
        {
            "name": "kernectorEvalOptional",
            "in": "query",
            "required": False,
            "schema": {"type": "string"},
        }
    )
    return document


def _add_required_query(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    params = op.setdefault("parameters", [])
    if not isinstance(params, list):
        return None
    params.append(
        {
            "name": "kernectorEvalRequired",
            "in": "query",
            "required": True,
            "schema": {"type": "string"},
        }
    )
    return document


def _remove_query_param(document: dict[str, Any]) -> dict[str, Any] | None:
    paths = document.get("paths") or {}
    if not isinstance(paths, dict):
        return None
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method in ("get", "post", "put", "patch", "delete"):
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            params = op.get("parameters")
            if not isinstance(params, list):
                continue
            for index, param in enumerate(params):
                if isinstance(param, dict) and param.get("in") == "query":
                    del params[index]
                    return document
            _ = path
    return None


def _add_optional_property(document: dict[str, Any]) -> dict[str, Any] | None:
    name = _first_schema_name(document)
    if name is None:
        return None
    schema = document["components"]["schemas"][name]
    if not isinstance(schema, dict):
        return None
    props = schema.setdefault("properties", {})
    if not isinstance(props, dict):
        return None
    props["kernectorEvalOptional"] = {"type": "string"}
    return document


def _add_required_property(document: dict[str, Any]) -> dict[str, Any] | None:
    name = _first_schema_name(document)
    if name is None:
        return None
    schema = document["components"]["schemas"][name]
    if not isinstance(schema, dict):
        return None
    props = schema.setdefault("properties", {})
    if not isinstance(props, dict):
        return None
    props["kernectorEvalRequired"] = {"type": "string"}
    required = schema.setdefault("required", [])
    if not isinstance(required, list):
        return None
    required.append("kernectorEvalRequired")
    return document


def _schema_is_referenced(document: dict[str, Any], name: str) -> bool:
    needle = f"#/components/schemas/{name}"
    return needle in json.dumps(document, sort_keys=True)


def _remove_schema(document: dict[str, Any]) -> dict[str, Any] | None:
    schemas = ((document.get("components") or {}).get("schemas") or {})
    if not isinstance(schemas, dict) or not schemas:
        return None
    for name in list(schemas):
        if _schema_is_referenced(document, str(name)):
            continue
        del schemas[name]
        return document
    return None


def _change_property_type(document: dict[str, Any]) -> dict[str, Any] | None:
    schemas = ((document.get("components") or {}).get("schemas") or {})
    if not isinstance(schemas, dict):
        return None
    for schema in schemas.values():
        if not isinstance(schema, dict):
            continue
        props = schema.get("properties") or {}
        if not isinstance(props, dict):
            continue
        for spec in props.values():
            if isinstance(spec, dict) and spec.get("type") == "string":
                spec["type"] = "integer"
                return document
    return None


def _restrict_enum(document: dict[str, Any]) -> dict[str, Any] | None:
    found = _first_enum_property(document)
    if found is None:
        return None
    schema_name, prop = found
    spec = document["components"]["schemas"][schema_name]["properties"][prop]
    spec["enum"] = list(spec["enum"][:-1])
    return document


def _add_enum_value(document: dict[str, Any]) -> dict[str, Any] | None:
    found = _first_enum_property(document)
    if found is None:
        return None
    schema_name, prop = found
    spec = document["components"]["schemas"][schema_name]["properties"][prop]
    spec["enum"] = list(spec["enum"]) + ["kernector_eval_added"]
    return document


def _description_only(document: dict[str, Any]) -> dict[str, Any] | None:
    info = document.setdefault("info", {})
    if not isinstance(info, dict):
        return None
    info["description"] = str(info.get("description") or "") + " kernector-eval-docs"
    return document


def _add_security_scheme(document: dict[str, Any]) -> dict[str, Any] | None:
    components = document.setdefault("components", {})
    if not isinstance(components, dict):
        return None
    schemes = components.setdefault("securitySchemes", {})
    if not isinstance(schemes, dict):
        return None
    schemes["kernectorEvalKey"] = {"type": "apiKey", "in": "header", "name": "X-Eval-Key"}
    return document


def _require_security(document: dict[str, Any]) -> dict[str, Any] | None:
    updated = _add_security_scheme(document)
    if updated is None:
        return None
    updated["security"] = [{"kernectorEvalKey": []}]
    return updated


def _add_optional_header(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    params = op.setdefault("parameters", [])
    if not isinstance(params, list):
        return None
    params.append(
        {
            "name": "X-Kernector-Eval-Optional",
            "in": "header",
            "required": False,
            "schema": {"type": "string"},
        }
    )
    return document


def _add_required_header(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    params = op.setdefault("parameters", [])
    if not isinstance(params, list):
        return None
    params.append(
        {
            "name": "X-Kernector-Eval-Required",
            "in": "header",
            "required": True,
            "schema": {"type": "string"},
        }
    )
    return document


def _deprecate_operation(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    if op.get("deprecated") is True:
        return None
    op["deprecated"] = True
    return document


def _add_error_response(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    responses = op.setdefault("responses", {})
    if not isinstance(responses, dict):
        return None
    if "418" in responses:
        return None
    responses["418"] = {"description": "kernector eval additive error"}
    return document


def _remove_success_response(document: dict[str, Any]) -> dict[str, Any] | None:
    path = _first_path(document)
    if path is None:
        return None
    found = _first_operation(document, path)
    if found is None:
        return None
    _method, op = found
    responses = op.get("responses")
    if not isinstance(responses, dict):
        return None
    for code in ("200", "201", "204"):
        if code in responses and len(responses) > 1:
            del responses[code]
            return document
    return None


def _bind_product() -> tuple[Callable[..., dict[str, str]], Callable[..., dict[str, Any]]]:
    workdir = Path(tempfile.mkdtemp(prefix="spike733-private-oas-"))
    db_path = workdir / "contract_change.sqlite"
    workspace = EVAL_WORKSPACE_UUID
    caller = ProjectAccessCaller(
        principal=Principal(user_id="eval_733", username="eval733"),
        workspace_id=workspace,
    )
    authorizer = TrustedWorkspaceAuthorizer(workspace)
    revisions = SqlContractRevisionStore(db_path, workspace)
    evidence = SqlChangeEvidenceStore(db_path, workspace)
    ingest = IngestContractRevision(
        workspace_id=workspace,
        revisions=revisions,
        normalizer=OfflineSpecificationNormalizer(),
        projects=_EvalProjects("eval-proj"),
        authorizer=authorizer,
    )
    compare = CompareAndPersistContractChange(
        workspace_id=workspace,
        revisions=revisions,
        normalizer=OfflineSpecificationNormalizer(),
        source=OasdiffContractChangeSource(OfflineOasdiffRunner()),
        evidence_store=evidence,
        authorizer=authorizer,
        profile=PRODUCTION_PROFILE,
    )

    def ingest_fn(*, document_bytes: bytes, contract_id: str, source_id: str) -> dict[str, str]:
        result = ingest.execute(
            IngestContractRevisionRequest(
                project_id="eval-proj",
                contract_id=contract_id,
                original_bytes=document_bytes,
                source_type="upload",
                source_id=source_id,
                caller=caller,
                media_hint=_media_hint(document_bytes),  # type: ignore[arg-type]
                declared_format="unknown",
                locator=source_id,
            )
        )
        return {"revision_id": result.revision.revision_id}

    def compare_fn(
        *,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
    ) -> dict[str, Any]:
        result = compare.execute(
            CompareContractChangeRequest(
                project_id="eval-proj",
                contract_id=contract_id,
                baseline_revision_id=baseline_revision_id,
                candidate_revision_id=candidate_revision_id,
                comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
                caller=caller,
            )
        )
        evidence_obj = result.evidence
        classification = None
        change_status = None
        reason_code = None
        change_ids: list[str] = []
        levels: list[str] = []
        if evidence_obj is not None:
            classification = str(evidence_obj.classification.value)
            change_status = str(evidence_obj.change_status.value)
            reason_code = (
                None if evidence_obj.reason_code is None else str(evidence_obj.reason_code.value)
            )
            change_ids = [item.change_id for item in evidence_obj.changes]
            levels = [str(item.severity) for item in evidence_obj.changes]
        return {
            "availability": str(result.availability),
            "classification": classification,
            "change_status": change_status,
            "reason_code": reason_code,
            "finding_count": len(change_ids),
            "change_ids": change_ids,
            "severities": levels,
        }

    return ingest_fn, compare_fn


def _alias_for(path: Path) -> str:
    return "private_spec_a" if path.name.upper().startswith("AWX") else "private_spec_b"


def run() -> dict[str, Any]:
    require_oasdiff_runtime()
    ingest_fn, compare_fn = _bind_product()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    originals_meta: list[dict[str, Any]] = []
    scenarios: list[dict[str, Any]] = []
    for spec_path in sorted(RAW_DIR.glob("*.yaml")):
        raw = spec_path.read_bytes()
        parsed = yaml.safe_load(raw.decode("utf-8"))
        alias = _alias_for(spec_path)
        independent_ok, independent_error = (
            _valid(parsed) if isinstance(parsed, dict) else (False, "root is not an object")
        )
        product = _product_ok(raw)
        originals_meta.append(
            {
                "alias": alias,
                "sha256": _sha256(raw),
                "openapi": None if not isinstance(parsed, dict) else str(parsed.get("openapi") or parsed.get("swagger") or ""),
                "independent_valid": independent_ok,
                "independent_error": independent_error,
                "product_ok": product,
            }
        )
        if not (independent_ok and product and isinstance(parsed, dict)):
            continue
        original_copy = OUT_DIR / f"{alias}_original.yaml"
        original_copy.write_bytes(raw)
        for mutation in _mutations(alias):
            candidate_doc = mutation["apply"](copy.deepcopy(parsed))
            record: dict[str, Any] = {
                "scenario_id": mutation["scenario_id"],
                "dataset": "REAL_API_CONTROLLED_CHANGES",
                "alias": alias,
                "category": mutation["category"],
                "expected_breaking": mutation["expected_breaking"],
                "original_sha256": _sha256(raw),
                "applied": candidate_doc is not None,
            }
            if candidate_doc is None:
                record["status"] = "NOT_APPLICABLE"
                record["reason"] = "mutation_not_applicable_to_this_specification"
                scenarios.append(record)
                continue
            cand_ok, cand_error = _valid(candidate_doc)
            candidate_bytes = _dump(candidate_doc)
            record["candidate_sha256"] = _sha256(candidate_bytes)
            record["candidate_independent_valid"] = cand_ok
            record["candidate_error"] = cand_error
            record["candidate_product_ok"] = _product_ok(candidate_bytes) if cand_ok else False
            (OUT_DIR / f"{mutation['scenario_id']}.yaml").write_bytes(candidate_bytes)
            if not (cand_ok and record["candidate_product_ok"]):
                record["status"] = "BLOCKED"
                record["reason"] = "candidate_failed_fail_closed_validation"
                scenarios.append(record)
                continue
            try:
                baseline_rev = ingest_fn(
                    document_bytes=raw,
                    contract_id=mutation["scenario_id"],
                    source_id=f"{mutation['scenario_id']}-baseline",
                )
                candidate_rev = ingest_fn(
                    document_bytes=candidate_bytes,
                    contract_id=mutation["scenario_id"],
                    source_id=f"{mutation['scenario_id']}-candidate",
                )
                compared = compare_fn(
                    contract_id=mutation["scenario_id"],
                    baseline_revision_id=baseline_rev["revision_id"],
                    candidate_revision_id=candidate_rev["revision_id"],
                )
            except Exception as exc:  # noqa: BLE001
                record["status"] = "BLOCKED"
                record["reason"] = f"{type(exc).__name__}"
                scenarios.append(record)
                continue
            record["status"] = "EXECUTED"
            record["product"] = compared
            predicted = compared.get("classification")
            record["predicted_breaking"] = (
                True if predicted == "breaking" else False if predicted == "non_breaking" else None
            )
            record["classification_matches_expected"] = (
                record["predicted_breaking"] is mutation["expected_breaking"]
                if record["predicted_breaking"] is not None
                else False
            )
            scenarios.append(record)
    executed = [row for row in scenarios if row.get("status") == "EXECUTED"]
    matched = [row for row in executed if row.get("classification_matches_expected")]
    summary = {
        "dataset": "REAL_API_CONTROLLED_CHANGES",
        "acceptance_grade": False,
        "originals": originals_meta,
        "scenario_count": len(scenarios),
        "executed": len(executed),
        "matched_expected": len(matched),
        "not_applicable": sum(1 for row in scenarios if row.get("status") == "NOT_APPLICABLE"),
        "blocked": sum(1 for row in scenarios if row.get("status") == "BLOCKED"),
        "downstream_impact": "NOT_APPLICABLE",
        "downstream_reason": "no genuine consumer, requirement, or test evidence bound to these APIs",
        "scenarios": [
            {
                "scenario_id": row["scenario_id"],
                "alias": row["alias"],
                "category": row["category"],
                "expected_breaking": row["expected_breaking"],
                "status": row.get("status"),
                "classification": (row.get("product") or {}).get("classification"),
                "change_status": (row.get("product") or {}).get("change_status"),
                "finding_count": (row.get("product") or {}).get("finding_count"),
                "change_ids": (row.get("product") or {}).get("change_ids"),
                "severities": (row.get("product") or {}).get("severities"),
                "classification_matches_expected": row.get("classification_matches_expected"),
                "reason_code": (row.get("product") or {}).get("reason_code"),
            }
            for row in scenarios
        ],
    }
    (OUT_DIR / "results.json").write_text(
        json.dumps({"originals": originals_meta, "scenarios": scenarios}, indent=2) + "\n",
        encoding="utf-8",
    )
    PUBLIC_SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_SUMMARY.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "originals": originals_meta,
                "scenario_count": summary["scenario_count"],
                "executed": summary["executed"],
                "matched_expected": summary["matched_expected"],
                "blocked": summary["blocked"],
                "not_applicable": summary["not_applicable"],
            },
            indent=2,
        )
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run private REAL_API_CONTROLLED_CHANGES")
    parser.parse_args()
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
