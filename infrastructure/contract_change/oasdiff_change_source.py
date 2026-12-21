"""Production ContractChangeSource backed by the pinned oasdiff runner."""

from __future__ import annotations

import json

from domain.contract_change.errors import TransientComparisonError
from domain.contract_change.models import (
    ContractChangeEvidence,
    FailedSide,
    NormalizedContractSpec,
)
from infrastructure.contract_change.classify import (
    classify_oasdiff_result,
    merge_lifecycle_stdout,
)
from infrastructure.contract_change.delta import coverage_miss_for_specs
from infrastructure.contract_change.lifecycle import (
    documents_use_lifecycle_fields,
    schema_contract_differs,
    strip_lifecycle_fields,
)
from infrastructure.contract_change.opaque import opaque_surfaces_differ
from infrastructure.contract_change.precheck import precheck_document
from infrastructure.contract_change.runner import DockerRunner, EngineRun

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
        run = self._engine_run(
            baseline.normalized_bytes, candidate.normalized_bytes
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

    def _engine_run(self, baseline_raw: bytes, candidate_raw: bytes) -> EngineRun:
        """Run the engine on originals, then on lifecycle-stripped copies.

        Args:
            baseline_raw (bytes): Baseline normalized bytes.
            candidate_raw (bytes): Candidate normalized bytes.

        Returns:
            EngineRun: One run, or the merged findings of both runs.
        """
        primary = self._runner.run_changelog(
            baseline=baseline_raw,
            candidate=candidate_raw,
            timeout_seconds=self._timeout_seconds,
        )
        if primary.transient and not primary.timed_out:
            return primary
        if not documents_use_lifecycle_fields(baseline_raw, candidate_raw):
            return primary
        secondary = self._runner.run_changelog(
            baseline=strip_lifecycle_fields(baseline_raw),
            candidate=strip_lifecycle_fields(candidate_raw),
            timeout_seconds=self._timeout_seconds,
        )
        if secondary.transient and not secondary.timed_out:
            return secondary
        return _merge_runs(primary, secondary, baseline_raw)


def _merge_runs(
    primary: EngineRun, secondary: EngineRun, baseline_raw: bytes
) -> EngineRun:
    """Combine two durable engine runs for classification.

    Args:
        primary (EngineRun): Run on the original documents.
        secondary (EngineRun): Run on lifecycle-stripped copies.
        baseline_raw (bytes): Original baseline bytes.

    Returns:
        EngineRun: Merged stdout and the stricter stop or exit state.
    """
    timed_out = primary.timed_out or secondary.timed_out
    truncated = primary.truncated or secondary.truncated
    merged = merge_lifecycle_stdout(
        primary.stdout,
        secondary.stdout,
        salvage_primary=_run_stopped(primary),
        salvage_secondary=_run_stopped(secondary),
        baseline_raw=baseline_raw,
    )
    stderr = "\n".join(part for part in (primary.stderr, secondary.stderr) if part)
    if merged is None:
        signal = _signal_exit(primary, secondary)
        return EngineRun(
            exit_code=signal if signal is not None else 2,
            stdout="",
            stderr=stderr or "lifecycle changelog merge failed",
            timed_out=timed_out,
            truncated=truncated,
            transient=False,
        )
    exit_code = _merged_exit(primary, secondary, merged, timed_out, truncated)
    return EngineRun(
        exit_code=exit_code,
        stdout=merged,
        stderr=stderr,
        timed_out=timed_out,
        truncated=truncated,
        transient=False,
    )


def _run_stopped(run: EngineRun) -> bool:
    if run.timed_out or run.truncated:
        return True
    return _is_signal_exit(run.exit_code)


def _is_signal_exit(exit_code: int | None) -> bool:
    return exit_code is not None and (exit_code < 0 or exit_code >= 128)


def _signal_exit(primary: EngineRun, secondary: EngineRun) -> int | None:
    for run in (primary, secondary):
        if _is_signal_exit(run.exit_code):
            return run.exit_code
    return None


def _merged_exit(
    primary: EngineRun,
    secondary: EngineRun,
    stdout: str,
    timed_out: bool,
    truncated: bool,
) -> int | None:
    signal = _signal_exit(primary, secondary)
    if signal is not None:
        return signal
    if timed_out or truncated:
        return primary.exit_code if primary.exit_code is not None else secondary.exit_code
    for run in (primary, secondary):
        if run.exit_code not in (0, 1, None):
            return run.exit_code
    try:
        parsed = json.loads(stdout) if stdout.strip() else []
    except json.JSONDecodeError:
        return 2
    if isinstance(parsed, list) and any(
        isinstance(entry, dict) and entry.get("level") == 3 for entry in parsed
    ):
        return 1
    if primary.exit_code == 1 or secondary.exit_code == 1:
        return 1
    return 0
