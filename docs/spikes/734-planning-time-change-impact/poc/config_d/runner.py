"""Config D runner — promptless oasdiff change detection for evaluation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from contracts.cases import CORE_DIMENSIONS, FORBIDDEN_GT_KEYS
from contracts.evaluation_modes import EvaluationMode, tag_result
from contracts.freeze import validate_run_record_pins
from contracts.predictions import ImpactPrediction, validate_prediction

from poc.config_d.runtime import build_product_callables, require_oasdiff_runtime

ADAPTER_VERSION = "0.1.0-d"


class ConfigDRunnerError(ValueError):
    """Raised when Config D cannot run fail-closed."""


@dataclass(frozen=True)
class ConfigDRunResult:
    """Validated prediction plus contract-change evidence summary."""

    prediction: ImpactPrediction
    contract_evidence: dict[str, Any]
    mode: str
    acceptance_grade: bool


def format_oasdiff_evidence(contract_evidence: dict[str, Any]) -> str:
    """Format persisted oasdiff findings for the impact-reasoner prompt.

    Args:
        contract_evidence (dict[str, Any]): Config D contract evidence payload.

    Returns:
        str: Compact oasdiff evidence summary for the model prompt.
    """
    change_ids = contract_evidence.get("change_ids") or []
    finding_count = contract_evidence.get("finding_count")
    return (
        f"oasdiff finding_count={finding_count}; "
        f"change_ids={json.dumps(list(change_ids))}; "
        f"availability={contract_evidence.get('availability')}"
    )


def run_config_d_case(
    *,
    case_id: str,
    pins: dict[str, Any],
    contract_id: str,
    baseline_bytes: bytes,
    candidate_bytes: bytes,
    ingest_fn: Callable[..., dict[str, str]] | None = None,
    compare_fn: Callable[..., dict[str, Any]] | None = None,
    evaluation_mode: str = "exploratory",
) -> ConfigDRunResult:
    """
    Execute Config D for one explicit revision pair.

    Calls landed ingest and compare when product callables are not injected.
    Never invents planning-time impact kinds. Core dimensions stay unsupported
    because PROTOCOL scoring vocabulary does not include contract detection.

    Args:
        case_id (str): Evaluation case identity.
        pins (dict[str, Any]): Promptless Config D run-record pins.
        contract_id (str): Same-contract identity for the revision pair.
        baseline_bytes (bytes): Baseline OpenAPI document.
        candidate_bytes (bytes): Candidate OpenAPI document.
        ingest_fn (Callable | None): Optional ingest seam for tests.
        compare_fn (Callable | None): Optional compare seam for tests.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.

    Returns:
        ConfigDRunResult: Validated prediction and evidence summary.

    Raises:
        ConfigDRunnerError: Pins, revisions, runtime, or compare failure.
    """
    if evaluation_mode not in {mode.value for mode in EvaluationMode}:
        raise ConfigDRunnerError(f"unknown evaluation_mode: {evaluation_mode!r}")
    if pins.get("config") != "D":
        raise ConfigDRunnerError("Config D runner requires pins.config == 'D'")
    try:
        validate_run_record_pins(pins)
    except Exception as exc:
        raise ConfigDRunnerError(str(exc)) from exc
    present_gt = FORBIDDEN_GT_KEYS.intersection(pins)
    if present_gt:
        raise ConfigDRunnerError(
            f"pins must not include GT fields: {sorted(present_gt)}"
        )
    if not str(contract_id or "").strip():
        raise ConfigDRunnerError("contract_id is required for a revision pair")
    if not baseline_bytes or not candidate_bytes:
        raise ConfigDRunnerError("explicit baseline and candidate revisions are required")

    if ingest_fn is None or compare_fn is None:
        try:
            require_oasdiff_runtime()
        except RuntimeError as exc:
            raise ConfigDRunnerError(str(exc)) from exc
        ingest_fn, compare_fn = build_product_callables()

    try:
        baseline = ingest_fn(
            document_bytes=baseline_bytes,
            contract_id=contract_id,
            source_id="baseline",
        )
        candidate = ingest_fn(
            document_bytes=candidate_bytes,
            contract_id=contract_id,
            source_id="candidate",
        )
        evidence = compare_fn(
            contract_id=contract_id,
            baseline_revision_id=baseline["revision_id"],
            candidate_revision_id=candidate["revision_id"],
        )
    except ConfigDRunnerError:
        raise
    except Exception as exc:
        raise ConfigDRunnerError(f"ingest/compare failed: {exc}") from exc

    availability = str(evidence.get("availability") or "")
    if availability and availability not in {"available", "EvidenceAvailability.AVAILABLE"}:
        if evidence.get("retryable"):
            raise ConfigDRunnerError("oasdiff compare unavailable; retry later")
        if availability.lower() not in {"available"}:
            # Product enums stringify as EvidenceAvailability.AVAILABLE.
            if "unavailable" in availability.lower() or availability.lower() == "unknown":
                raise ConfigDRunnerError(f"oasdiff compare {availability}")

    finding_count = int(evidence.get("finding_count") or 0)
    gaps = [
        "contract_detection_not_in_core_scoring_vocabulary",
        f"oasdiff_finding_count={finding_count}",
    ]
    prediction = validate_prediction(
        {
            "case_id": case_id,
            "config": "D",
            "adapter_version": str(pins.get("adapter_version") or ADAPTER_VERSION),
            "pins": dict(pins),
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": sorted(CORE_DIMENSIONS),
            "out_of_scope_dimensions": [],
            "no_impact": False,
            "product_gaps": gaps,
            "citations_valid": None,
        }
    )
    mode = EvaluationMode(evaluation_mode)
    tagged = tag_result(mode=mode, measured=True, metrics={})
    return ConfigDRunResult(
        prediction=prediction,
        contract_evidence=dict(evidence),
        mode=tagged["mode"],
        acceptance_grade=bool(tagged["acceptance_grade"]),
    )
