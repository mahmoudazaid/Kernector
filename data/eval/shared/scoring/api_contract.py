"""API-contract accuracy denominators that exclude invalid and inapplicable cases."""

from __future__ import annotations

from pathlib import Path

from shared.validation.packages import case_id_of, case_records, load_json


def breaking_change_accuracy_denominator(package_dir: Path) -> list[str]:
    """Return case ids eligible for breaking-change accuracy scoring.

    Invalid OpenAPI pairs and ``NOT_APPLICABLE`` controlled scenarios are
    excluded. This helper does not execute a benchmark.

    Args:
        package_dir (Path): ``benchmarks/api_contract`` directory.

    Returns:
        list[str]: Eligible case identifiers.
    """
    manifest = load_json(package_dir / "manifest.json")
    applicability = load_json(package_dir / "applicability.json")
    cases = load_json(package_dir / "cases.json")
    validation = {
        row["path"]: row for row in manifest.get("independent_spec_validation") or []
    }
    pair_eligibility = {
        row["pair_id"]: row for row in manifest.get("pair_eligibility") or []
    }
    not_applicable = {
        row["scenario_id"]
        for row in applicability.get("scenarios") or []
        if row.get("status") == "NOT_APPLICABLE"
    }
    eligible: list[str] = []
    for record in case_records(cases):
        case_id = case_id_of(record)
        if case_id in not_applicable:
            continue
        revision_kind = str(record.get("revision_kind") or "")
        if revision_kind == "historical_public_revision_pair":
            pair = pair_eligibility.get(case_id) or {}
            if pair.get("breaking_change_scoring") is True:
                eligible.append(case_id)
            continue
        if revision_kind == "no_change_identity_pair":
            spec_name = case_id.removeprefix("no-change-") + ".yaml"
            row = validation.get(spec_name) or {}
            if row.get("openapi_valid") is True:
                eligible.append(case_id)
            continue
        if revision_kind == "controlled_mutation_of_authorized_private_spec":
            status = next(
                (
                    row.get("status")
                    for row in applicability.get("scenarios") or []
                    if row.get("scenario_id") == case_id
                ),
                None,
            )
            if status == "EXECUTED":
                eligible.append(case_id)
            continue
        eligible.append(case_id)
    return eligible
