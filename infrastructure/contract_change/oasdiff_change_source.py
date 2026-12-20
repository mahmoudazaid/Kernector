"""Production ContractChangeSource backed by the pinned oasdiff runner."""

from __future__ import annotations

from domain.contract_change.errors import TransientComparisonError
from domain.contract_change.models import (
    ContractChangeEvidence,
    FailedSide,
    NormalizedContractSpec,
)
from infrastructure.contract_change.classify import classify_oasdiff_result
from infrastructure.contract_change.delta import coverage_miss_for_specs
from infrastructure.contract_change.lifecycle import (
    engine_compare_copies,
    schema_contract_differs,
)
from infrastructure.contract_change.opaque import opaque_surfaces_differ
from infrastructure.contract_change.precheck import precheck_document
from infrastructure.contract_change.runner import DockerRunner

_DEFAULT_TIMEOUT_SECONDS = 10.0


class OasdiffContractChangeSource:
    """Compare two normalized specs offline. No oasdiff types leave this class."""

    def __init__(
        self,
        runner: DockerRunner,
        *,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._runner = runner
        self._timeout_seconds = timeout_seconds

    def compare(
        self,
        *,
        baseline: NormalizedContractSpec,
        candidate: NormalizedContractSpec,
    ) -> ContractChangeEvidence:
        warnings = baseline.warnings + candidate.warnings
        baseline_code, baseline_detail = precheck_document(baseline.normalized_bytes)
        candidate_code, candidate_detail = precheck_document(candidate.normalized_bytes)
        if baseline_code or candidate_code:
            side: FailedSide
            if baseline_code and candidate_code:
                side = "both"
                reason = baseline_code
                detail = f"baseline: {baseline_detail}; candidate: {candidate_detail}"
            elif baseline_code:
                side = "baseline"
                reason = baseline_code
                detail = baseline_detail
            else:
                side = "candidate"
                reason = candidate_code or "invalid_spec"
                detail = candidate_detail
            mapped = classify_oasdiff_result(
                exit_code=None,
                stdout="",
                stderr="",
                timed_out=False,
                truncated=False,
                transient=False,
                baseline_fingerprint=baseline.normalized_fingerprint,
                candidate_fingerprint=candidate.normalized_fingerprint,
                opaque_mismatch=False,
                precheck_reason=reason,
                precheck_detail=detail,
                failed_side=side,
                normalization_warnings=warnings,
            )
            if mapped.evidence is None:
                raise TransientComparisonError(mapped.message or "precheck failed")
            return mapped.evidence

        opaque = opaque_surfaces_differ(
            baseline.normalized_bytes, candidate.normalized_bytes
        )
        coverage_miss = coverage_miss_for_specs(
            baseline.normalized_bytes, candidate.normalized_bytes
        )
        if schema_contract_differs(
            baseline.normalized_bytes, candidate.normalized_bytes
        ):
            coverage_miss = True
        engine_baseline, engine_candidate = engine_compare_copies(
            baseline.normalized_bytes, candidate.normalized_bytes
        )
        run = self._runner.run_changelog(
            baseline=engine_baseline,
            candidate=engine_candidate,
            timeout_seconds=self._timeout_seconds,
        )
        mapped = classify_oasdiff_result(
            exit_code=run.exit_code,
            stdout=run.stdout,
            stderr=run.stderr,
            timed_out=run.timed_out,
            truncated=run.truncated,
            transient=run.transient,
            transient_message=run.transient_message,
            baseline_fingerprint=baseline.normalized_fingerprint,
            candidate_fingerprint=candidate.normalized_fingerprint,
            opaque_mismatch=opaque,
            coverage_miss=coverage_miss,
            normalization_warnings=warnings,
        )
        if not mapped.durable or mapped.evidence is None:
            raise TransientComparisonError(mapped.message or "transient engine failure")
        return mapped.evidence
