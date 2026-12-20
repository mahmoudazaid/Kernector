"""Label-blind oasdiff result mapping (ADR 0021 precedence).

Inputs are exit code, stdout/stderr, timeout flags, fingerprints, opaque
comparison, and an optional coverage miss. Gold labels are never read.
INFO-only ``non_breaking`` requires an opaque-surface match and a coverage
hit. Fingerprint equality is not an extra gate on that path.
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
from domain.errors import DomainValidationError
from infrastructure.contract_change.category_map import change_category
from infrastructure.contract_change.profile import ENGINE_NAME, ENGINE_VERSION

_SIGNAL_EXIT_MIN = 128
_DOCKER_START_FAILURES = frozenset({125, 126, 127})
_PRECHECK_REASONS = {
    "parse_error": UnknownReasonCode.COMPARISON_FAILED,
    "invalid_spec": UnknownReasonCode.COMPARISON_FAILED,
    "unsupported_version": UnknownReasonCode.UNSUPPORTED_VERSION,
    "conversion_required": UnknownReasonCode.UNSUPPORTED_FEATURE,
}
_EXTERNAL_REF = re.compile(r"disallowed external reference: \"https?://")
_DETECTOR = f"{ENGINE_NAME}@{ENGINE_VERSION}"
_BACKTICK = re.compile(r"`([^`]*)`")
_FROM_TO = re.compile(
    r"(?:changed|increased|decreased) from `([^`]*)` to `([^`]*)`",
    re.IGNORECASE,
)
_PARAM_NAME = re.compile(
    r"`(?:query|header|path|cookie)` request parameter `([^`]+)`",
    re.IGNORECASE,
)
_PROPERTY_NAME = re.compile(
    r"the `([^`]+)` (?:request|response)(?:'s)? property|"
    r"(?:request|response)(?:'s)? property `([^`]+)`|"
    r"(?:the )?(?:new )?(?:optional |required )?property `([^`]+)`",
    re.IGNORECASE,
)
_HEADER_NAME = re.compile(r"response header `([^`]+)`", re.IGNORECASE)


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


def _non_blank(value: str | None) -> str | None:
    if value is None:
        return None
    if not value.strip():
        return None
    return value


def _join_path(path: str, name: str | None) -> str | None:
    if name and path:
        return f"{path}.{name}"
    return name or path or None


def _field_path_for(entry: dict, summary: str) -> str | None:
    """Derive a stable field path from the rule family, or ``None``."""
    change_id = str(entry.get("id") or "")
    path = str(entry.get("path") or "")
    param = _PARAM_NAME.search(summary)
    if param is not None:
        return _join_path(path, param.group(1))
    prop = _PROPERTY_NAME.search(summary)
    if prop is not None:
        return _join_path(path, prop.group(1) or prop.group(2) or prop.group(3))
    header = _HEADER_NAME.search(summary)
    if header is not None:
        return _join_path(path, header.group(1))
    if "parameter" in change_id:
        ticks = _BACKTICK.findall(summary)
        names = [tick for tick in ticks if tick not in {"query", "header", "path", "cookie"}]
        if names:
            return _join_path(path, names[-1] if "enum value" in summary else names[0])
    if change_id.startswith("api-version"):
        return "info.version"
    if path and (
        "request-body" in change_id
        or "response-body" in change_id
        or change_id.startswith("api-path")
        or change_id.startswith("endpoint-")
    ):
        return path
    return None


def _field_details(entry: dict) -> tuple[str | None, str | None, str | None]:
    """Derive field path and before/after values from real engine keys and text."""
    summary = str(entry.get("text") or "")
    previous = _non_blank(_optional_str(entry, "from"))
    new = _non_blank(_optional_str(entry, "to"))
    match = _FROM_TO.search(summary)
    if match is not None:
        previous = previous or _non_blank(match.group(1))
        new = new or _non_blank(match.group(2))
    return _field_path_for(entry, summary), previous, new


def _item_from_entry(entry: dict) -> ContractChangeItem | None:
    level = _level(entry.get("level"))
    change_id = entry.get("id")
    summary = entry.get("text")
    if level not in ("err", "warn", "info") or not isinstance(change_id, str):
        return None
    if not change_id.strip() or not isinstance(summary, str) or not summary.strip():
        return None
    classification = {
        "err": CompatibilityClassification.BREAKING,
        "warn": CompatibilityClassification.UNKNOWN,
        "info": CompatibilityClassification.NON_BREAKING,
    }[level]
    field_path, previous, new = _field_details(entry)
    try:
        return ContractChangeItem(
            change_id=change_id,
            location=_location(entry),
            classification=classification,
            severity=level,  # type: ignore[arg-type]
            summary=summary[:200],
            provenance=f"oasdiff:{change_id}",
            category=change_category(change_id),
            operation=_optional_str(entry, "operation"),
            field_path=field_path,
            previous_value=previous,
            new_value=new,
        )
    except DomainValidationError:
        return ContractChangeItem(
            change_id=change_id,
            location=_location(entry),
            classification=classification,
            severity=level,  # type: ignore[arg-type]
            summary=summary[:200],
            provenance=f"oasdiff:{change_id}",
            category=change_category(change_id),
            operation=_optional_str(entry, "operation"),
        )


def _salvage_array(text: str) -> tuple[ContractChangeItem, ...]:
    """Return complete changelog objects from a truncated JSON array."""
    start = text.find("[")
    if start < 0:
        return ()
    decoder = json.JSONDecoder()
    index = start + 1
    items: list[ContractChangeItem] = []
    length = len(text)
    while index < length:
        while index < length and text[index] in " \t\r\n,":
            index += 1
        if index >= length or text[index] == "]":
            break
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            break
        index = end
        if not isinstance(value, dict):
            break
        item = _item_from_entry(value)
        if item is None:
            break
        items.append(item)
    return tuple(items)


def _parse_items(stdout: str) -> tuple[bool, tuple[ContractChangeItem, ...]]:
    """Return ``(ok, items)``. Invalid changelog entries fail a complete output."""
    text = stdout.strip()
    if not text:
        return True, ()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return False, _salvage_array(text)
    if not isinstance(parsed, list):
        return False, ()
    items: list[ContractChangeItem] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            return False, ()
        item = _item_from_entry(entry)
        if item is None:
            return False, ()
        items.append(item)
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


def merge_lifecycle_stdout(primary: str, secondary: str) -> str | None:
    """Union two changelog arrays, dropping second-run reactivation notes.

    Args:
        primary (str): Changelog JSON from the original documents.
        secondary (str): Changelog JSON from lifecycle-stripped copies.

    Returns:
        str | None: Merged JSON array, or None when either output is not a
        changelog array of objects.
    """
    first = _changelog_entries(primary)
    second = _changelog_entries(secondary)
    if first is None or second is None:
        return None
    merged: list[dict] = []
    seen: set[tuple[object, ...]] = set()
    for entry in first:
        key = _entry_key(entry)
        if key in seen:
            continue
        seen.add(key)
        merged.append(entry)
    for entry in second:
        change_id = entry.get("id")
        if isinstance(change_id, str) and "reactivated" in change_id:
            continue
        key = _entry_key(entry)
        if key in seen:
            continue
        seen.add(key)
        merged.append(entry)
    return json.dumps(merged)


def _changelog_entries(stdout: str) -> list[dict] | None:
    text = stdout.strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list):
        return None
    entries: list[dict] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            return None
        entries.append(entry)
    return entries


def _entry_key(entry: dict) -> tuple[object, ...]:
    return (
        entry.get("id"),
        entry.get("operation"),
        entry.get("path"),
        entry.get("text"),
        entry.get("level"),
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

    docker_start_failed = exit_code in _DOCKER_START_FAILURES
    if transient or docker_start_failed:
        # Spawn/daemon failures happen before verified findings (D13).
        # Timeout after start is handled below as a durable incomplete run.
        if not timed_out:
            return MappedEngineResult(
                durable=False,
                evidence=None,
                retryable=True,
                message=transient_message
                or (
                    f"docker start failed with exit {exit_code}"
                    if docker_start_failed
                    else "transient engine failure"
                ),
            )

    parse_ok, items = _parse_items(stdout)
    breaking = tuple(
        item
        for item in items
        if item.classification is CompatibilityClassification.BREAKING
    )
    signalled = exit_code is not None and (
        exit_code < 0 or exit_code >= _SIGNAL_EXIT_MIN
    )
    stopped = timed_out or truncated or signalled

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
    if not parse_ok:
        return _failed(
            baseline_fingerprint,
            candidate_fingerprint,
            "malformed engine output",
            normalization_warnings,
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
    if exit_code == 1 and not breaking:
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
    if opaque_mismatch is None:
        return _unconfirmed(
            baseline_fingerprint,
            candidate_fingerprint,
            items,
            normalization_warnings,
            limitations=("opaque_surface_limit",),
        )
    if opaque_mismatch:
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
