"""Label-blind oasdiff result mapping (ADR 0021 precedence).

Inputs are exit code, stdout/stderr, timeout flags, fingerprints, opaque
comparison, and an optional coverage miss. Gold labels are never read.
INFO-only ``non_breaking`` requires an opaque-surface match. Fingerprint
equality is not an extra gate on that path.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    FailedSide,
    UnknownReasonCode,
)
from infrastructure.contract_change.category_map import change_category
from infrastructure.contract_change.profile import ENGINE_NAME, ENGINE_VERSION

_SIGNAL_EXIT_MIN = 128
_PRECHECK_REASONS = {
    "parse_error": UnknownReasonCode.COMPARISON_FAILED,
    "invalid_spec": UnknownReasonCode.COMPARISON_FAILED,
    "unsupported_version": UnknownReasonCode.UNSUPPORTED_VERSION,
    "conversion_required": UnknownReasonCode.UNSUPPORTED_FEATURE,
}
_EXTERNAL_REF = re.compile(r"disallowed external reference: \"https?://")
_DETECTOR = f"{ENGINE_NAME}@{ENGINE_VERSION}"


@dataclass(frozen=True, slots=True)
class MappedEngineResult:
    """Durable evidence, or a retryable transient failure with no evidence."""

    durable: bool
    evidence: ContractChangeEvidence | None
    retryable: bool
    message: str | None = None


def _level(raw: object) -> str:
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, (int, float)):
        return {3: "err", 2: "warn", 1: "info"}.get(int(raw), "")
    text = str(raw or "").strip().lower()
    return {
        "error": "err",
        "err": "err",
        "warn": "warn",
        "warning": "warn",
        "info": "info",
    }.get(text, "")


def _location(entry: dict) -> str:
    operation = str(entry.get("operation") or "").upper()
    path = str(entry.get("path") or "")
    if operation and path:
        return f"{operation} {path}"
    return path or str(entry.get("section") or "unknown")


def _optional_str(entry: dict, key: str) -> str | None:
    value = entry.get(key)
    if isinstance(value, str) and value.strip():
        return value
    return None


def _parse_items(stdout: str) -> tuple[bool, tuple[ContractChangeItem, ...]]:
    """Return ``(ok, items)``. Invalid changelog entries fail the whole output."""
    text = stdout.strip()
    if not text:
        return True, ()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return False, ()
    if not isinstance(parsed, list):
        return False, ()
    items: list[ContractChangeItem] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            return False, ()
        level = _level(entry.get("level"))
        change_id = entry.get("id")
        summary = entry.get("text")
        if level not in ("err", "warn", "info") or not isinstance(change_id, str):
            return False, ()
        if not change_id.strip() or not isinstance(summary, str) or not summary.strip():
            return False, ()
        classification = {
            "err": CompatibilityClassification.BREAKING,
            "warn": CompatibilityClassification.UNKNOWN,
            "info": CompatibilityClassification.NON_BREAKING,
        }[level]
        items.append(
            ContractChangeItem(
                change_id=change_id,
                location=_location(entry),
                classification=classification,
                severity=level,  # type: ignore[arg-type]
                summary=summary[:200],
                provenance=f"oasdiff:{change_id}",
                category=change_category(change_id),
                operation=_optional_str(entry, "operation"),
                field_path=_optional_str(entry, "source"),
                previous_value=_optional_str(entry, "from"),
                new_value=_optional_str(entry, "to"),
            )
        )
    return True, tuple(items)


def _evidence(
    *,
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    classification: CompatibilityClassification,
    change_status: ChangeStatus,
    completeness: Completeness,
    reason: UnknownReasonCode | None,
    changes: tuple[ContractChangeItem, ...],
    limitations: tuple[str, ...] = (),
    failed_side: FailedSide | None = None,
    failure_message: str | None = None,
    normalization_warnings: tuple[str, ...] = (),
) -> ContractChangeEvidence:
    return ContractChangeEvidence(
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_fingerprint,
        classification=classification,
        change_status=change_status,
        completeness=completeness,
        detector=_DETECTOR,
        reason_code=reason,
        changes=changes,
        engine_name=ENGINE_NAME,
        engine_version=ENGINE_VERSION,
        normalization_warnings=normalization_warnings,
        comparison_limitations=limitations,
        failed_side=failed_side,
        failure_message=failure_message,
    )


def classify_oasdiff_result(
    *,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    timed_out: bool,
    truncated: bool,
    transient: bool,
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    opaque_mismatch: bool | None,
    precheck_reason: str | None = None,
    precheck_detail: str | None = None,
    failed_side: FailedSide | None = None,
    coverage_miss: bool = False,
    normalization_warnings: tuple[str, ...] = (),
    transient_message: str | None = None,
) -> MappedEngineResult:
    """Apply ADR 0021 mapping precedence. First match wins."""
    if precheck_reason is not None:
        reason = _PRECHECK_REASONS.get(
            precheck_reason, UnknownReasonCode.COMPARISON_FAILED
        )
        side: FailedSide = failed_side or "engine"
        return MappedEngineResult(
            durable=True,
            retryable=False,
            evidence=_evidence(
                baseline_fingerprint=baseline_fingerprint,
                candidate_fingerprint=candidate_fingerprint,
                classification=CompatibilityClassification.UNKNOWN,
                change_status=ChangeStatus.UNKNOWN,
                completeness=Completeness.COMPLETE,
                reason=reason,
                changes=(),
                limitations=("precheck",),
                failed_side=side,
                failure_message=precheck_detail or precheck_reason,
                normalization_warnings=normalization_warnings,
            ),
        )

    parse_ok, items = _parse_items(stdout)
    breaking = tuple(
        item
        for item in items
        if item.classification is CompatibilityClassification.BREAKING
    )
    signalled = exit_code is not None and exit_code >= _SIGNAL_EXIT_MIN
    stopped = timed_out or truncated or signalled

    if not transient and exit_code in (0, 1) and not parse_ok:
        return _failed(
            baseline_fingerprint,
            candidate_fingerprint,
            "malformed engine output",
            normalization_warnings,
        )
    if stopped and breaking:
        return MappedEngineResult(
            durable=True,
            retryable=False,
            evidence=_evidence(
                baseline_fingerprint=baseline_fingerprint,
                candidate_fingerprint=candidate_fingerprint,
                classification=CompatibilityClassification.BREAKING,
                change_status=ChangeStatus.CHANGED,
                completeness=Completeness.INCOMPLETE,
                reason=None,
                changes=breaking,
                limitations=("incomplete_run",),
                normalization_warnings=normalization_warnings,
            ),
        )
    if stopped:
        return MappedEngineResult(
            durable=True,
            retryable=False,
            evidence=_evidence(
                baseline_fingerprint=baseline_fingerprint,
                candidate_fingerprint=candidate_fingerprint,
                classification=CompatibilityClassification.UNKNOWN,
                change_status=ChangeStatus.UNKNOWN,
                completeness=Completeness.INCOMPLETE,
                reason=UnknownReasonCode.INCOMPLETE_COMPARISON,
                changes=tuple(
                    item
                    for item in items
                    if item.classification is not CompatibilityClassification.BREAKING
                ),
                failed_side="engine",
                failure_message="engine run stopped before a complete result",
                normalization_warnings=normalization_warnings,
            ),
        )
    if transient:
        return MappedEngineResult(
            durable=False,
            evidence=None,
            retryable=True,
            message=transient_message or "transient engine failure",
        )
    if exit_code not in (0, 1):
        reason = UnknownReasonCode.COMPARISON_FAILED
        message = "engine comparison failed"
        if _EXTERNAL_REF.search(stderr):
            reason = UnknownReasonCode.EXTERNAL_REF_UNRESOLVED
            message = "disallowed external reference"
        return _failed(
            baseline_fingerprint,
            candidate_fingerprint,
            message,
            normalization_warnings,
            reason=reason,
        )
    if not parse_ok or (exit_code == 1 and not breaking):
        return _failed(
            baseline_fingerprint,
            candidate_fingerprint,
            "engine output was inconsistent",
            normalization_warnings,
        )
    if breaking:
        return MappedEngineResult(
            durable=True,
            retryable=False,
            evidence=_evidence(
                baseline_fingerprint=baseline_fingerprint,
                candidate_fingerprint=candidate_fingerprint,
                classification=CompatibilityClassification.BREAKING,
                change_status=ChangeStatus.CHANGED,
                completeness=Completeness.COMPLETE,
                reason=None,
                changes=items,
                normalization_warnings=normalization_warnings,
            ),
        )
    if any(
        item.classification is CompatibilityClassification.UNKNOWN for item in items
    ):
        return _unconfirmed(
            baseline_fingerprint,
            candidate_fingerprint,
            items,
            normalization_warnings,
            limitations=("warn_without_err",),
        )
    mismatch = True if opaque_mismatch is None else opaque_mismatch
    if mismatch:
        return _unconfirmed(
            baseline_fingerprint,
            candidate_fingerprint,
            items,
            normalization_warnings,
            limitations=("opaque_surface_mismatch",),
        )
    if coverage_miss:
        return _unconfirmed(
            baseline_fingerprint,
            candidate_fingerprint,
            items,
            normalization_warnings,
            limitations=("coverage_matrix_miss",),
        )
    if items:
        return MappedEngineResult(
            durable=True,
            retryable=False,
            evidence=_evidence(
                baseline_fingerprint=baseline_fingerprint,
                candidate_fingerprint=candidate_fingerprint,
                classification=CompatibilityClassification.NON_BREAKING,
                change_status=ChangeStatus.CHANGED,
                completeness=Completeness.COMPLETE,
                reason=None,
                changes=items,
                normalization_warnings=normalization_warnings,
            ),
        )
    if baseline_fingerprint != candidate_fingerprint:
        return _unconfirmed(
            baseline_fingerprint,
            candidate_fingerprint,
            (),
            normalization_warnings,
            limitations=("fingerprint_mismatch_empty_diff",),
        )
    return MappedEngineResult(
        durable=True,
        retryable=False,
        evidence=_evidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            reason=None,
            changes=(),
            normalization_warnings=normalization_warnings,
        ),
    )


def _failed(
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    message: str,
    normalization_warnings: tuple[str, ...],
    *,
    reason: UnknownReasonCode = UnknownReasonCode.COMPARISON_FAILED,
) -> MappedEngineResult:
    return MappedEngineResult(
        durable=True,
        retryable=False,
        evidence=_evidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.UNKNOWN,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            reason=reason,
            changes=(),
            failed_side="engine",
            failure_message=message,
            normalization_warnings=normalization_warnings,
        ),
    )


def _unconfirmed(
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    changes: tuple[ContractChangeItem, ...],
    normalization_warnings: tuple[str, ...],
    *,
    limitations: tuple[str, ...],
) -> MappedEngineResult:
    return MappedEngineResult(
        durable=True,
        retryable=False,
        evidence=_evidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.UNKNOWN,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            reason=UnknownReasonCode.UNCONFIRMED_CHANGE,
            changes=changes,
            limitations=limitations,
            normalization_warnings=normalization_warnings,
        ),
    )
