"""API contract change domain types (ADR 0021).

Provider- and framework-agnostic. No oasdiff, converter, or I/O types.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

from domain.errors import DomainValidationError
from domain.knowledge import SourceReference, fingerprint_text


class NormalizationFidelity(StrEnum):
    """How closely normalized bytes preserve the original semantics."""

    EXACT = "exact"
    EQUIVALENT = "equivalent"
    LOSSY = "lossy"
    UNSUPPORTED = "unsupported"
    INVALID = "invalid"


class CompatibilityClassification(StrEnum):
    """Overall or item-level compatibility outcome."""

    BREAKING = "breaking"
    NON_BREAKING = "non_breaking"
    UNKNOWN = "unknown"


class ChangeStatus(StrEnum):
    """Whether a comparison established a change, identity, or neither."""

    CHANGED = "changed"
    UNCHANGED = "unchanged"
    UNKNOWN = "unknown"


class Completeness(StrEnum):
    """Whether the comparison result is complete or truncated."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class UnknownReasonCode(StrEnum):
    """Closed reason set when classification is unknown (ADR 0021 D4)."""

    UNSUPPORTED_VERSION = "unsupported_version"
    UNSUPPORTED_FEATURE = "unsupported_feature"
    COMPARISON_FAILED = "comparison_failed"
    INCOMPLETE_COMPARISON = "incomplete_comparison"
    NORMALIZATION_LOSS = "normalization_loss"
    EXTERNAL_REF_UNRESOLVED = "external_ref_unresolved"
    UNCONFIRMED_CHANGE = "unconfirmed_change"


class ChangeCategory(StrEnum):
    """Closed item category set (ADR 0021 Gate A / #738)."""

    ENDPOINT_REMOVED = "endpoint_removed"
    ENDPOINT_MODIFIED = "endpoint_modified"
    ENDPOINT_ADDED = "endpoint_added"
    REQUEST_SCHEMA = "request_schema"
    RESPONSE_SCHEMA = "response_schema"
    FIELD_ADDED = "field_added"
    FIELD_REMOVED = "field_removed"
    REQUIRED_OPTIONAL = "required_optional"
    TYPE_FORMAT = "type_format"
    AUTH_SECURITY = "auth_security"
    HTTP_STATUS = "http_status"
    PARAMETER_VALIDATION = "parameter_validation"
    OTHER = "other"
    UNKNOWN = "unknown"


class EvidenceAvailability(StrEnum):
    """Reader outcome for one explicit comparison profile (ADR 0021)."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class NormalizationFailureCode(StrEnum):
    """Why normalization refused a success result."""

    INVALID_SPEC = "invalid_spec"
    UNSUPPORTED_VERSION = "unsupported_version"
    UNSUPPORTED_FEATURE = "unsupported_feature"
    CONVERSION_REQUIRED = "conversion_required"
    PARSE_ERROR = "parse_error"
    NORMALIZATION_LOSS = "normalization_loss"


MediaHint = Literal["json", "yaml", "unknown"]
DeclaredFormat = Literal["swagger_2", "openapi_3_0", "openapi_3_1", "unknown"]
NormalizedFormat = Literal["openapi_3_0", "openapi_3_1"]
SourceKind = Literal["upload", "path", "revision_ref", "synthetic_fixture"]
ItemSeverity = Literal["err", "warn", "info", "unknown"]
FailedSide = Literal["baseline", "candidate", "both", "engine"]

# Truncate stored before/after snippets so evidence rows stay bounded (Gate A).
MAX_CHANGE_VALUE_CHARS = 2048

_LOSSLESS_FIDELITIES = frozenset(
    {NormalizationFidelity.EXACT, NormalizationFidelity.EQUIVALENT}
)


def _require_non_empty_str(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainValidationError(f"{name} must be a non-empty string")
    return value


def _require_bytes(value: object, name: str) -> bytes:
    if not isinstance(value, (bytes, bytearray)):
        raise DomainValidationError(f"{name} must be bytes")
    return bytes(value)


def _optional_non_empty(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _require_non_empty_str(value, name)


def _optional_truncated(value: object, name: str) -> str | None:
    if value is None:
        return None
    text = _require_non_empty_str(value, name)
    if len(text) > MAX_CHANGE_VALUE_CHARS:
        return text[:MAX_CHANGE_VALUE_CHARS]
    return text


def _require_string_tuple(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, tuple):
        raise DomainValidationError(f"{name} must be a tuple of strings")
    for item in value:
        if not isinstance(item, str):
            raise DomainValidationError(f"{name} must contain only strings")
    return value


@dataclass(frozen=True, slots=True)
class ContractDocumentProvenance:
    """Where a contract document came from (no persistence in #735)."""

    source_kind: SourceKind
    locator: str | None = None
    captured_at: datetime | None = None
    source_reference: SourceReference | None = None

    def __post_init__(self) -> None:
        if self.source_kind not in (
            "upload",
            "path",
            "revision_ref",
            "synthetic_fixture",
        ):
            raise DomainValidationError(
                "source_kind must be a known SourceKind, "
                f"got {type(self.source_kind).__name__}"
            )
        if self.locator is not None and (
            not isinstance(self.locator, str) or not self.locator.strip()
        ):
            raise DomainValidationError("locator must be a non-empty string when set")
        if self.captured_at is not None:
            if not isinstance(self.captured_at, datetime):
                raise DomainValidationError("captured_at must be a datetime")
            if self.captured_at.tzinfo is None:
                raise DomainValidationError("captured_at must be timezone-aware")
        if self.source_reference is not None and not isinstance(
            self.source_reference, SourceReference
        ):
            raise DomainValidationError(
                "source_reference must be a SourceReference when set"
            )


def _is_safe_relative_path(path: str) -> bool:
    """Reject URI schemes, Windows paths, ``.`` / ``..`` segments, and empty parts."""
    if any(c in path for c in "\\:\0") or any(
        part in ("", ".", "..") for part in path.split("/")
    ):
        return False
    return True


@dataclass(frozen=True, slots=True)
class ReferencedContractDocument:
    """A relative-file companion document for normalization (#736 bundling)."""

    relative_path: str
    raw_bytes: bytes

    def __post_init__(self) -> None:
        path = _require_non_empty_str(self.relative_path, "relative_path")
        if not _is_safe_relative_path(path):
            raise DomainValidationError(
                "relative_path must be a safe relative path without "
                "'.'/'..' segments, URI schemes, or backslashes; strip a "
                "leading './' before constructing"
            )
        object.__setattr__(self, "raw_bytes", _require_bytes(self.raw_bytes, "raw_bytes"))


@dataclass(frozen=True, slots=True)
class ContractDocumentInput:
    """Raw contract document presented for normalization."""

    raw_bytes: bytes
    media_hint: MediaHint
    declared_format: DeclaredFormat
    content_fingerprint: str
    provenance: ContractDocumentProvenance
    referenced_documents: tuple[ReferencedContractDocument, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "raw_bytes", _require_bytes(self.raw_bytes, "raw_bytes"))
        if self.media_hint not in ("json", "yaml", "unknown"):
            raise DomainValidationError(
                "media_hint must be json|yaml|unknown, "
                f"got {type(self.media_hint).__name__}"
            )
        if self.declared_format not in (
            "swagger_2",
            "openapi_3_0",
            "openapi_3_1",
            "unknown",
        ):
            raise DomainValidationError(
                "declared_format must be swagger_2|openapi_3_0|openapi_3_1|unknown"
            )
        _require_non_empty_str(self.content_fingerprint, "content_fingerprint")
        if not isinstance(self.provenance, ContractDocumentProvenance):
            raise DomainValidationError(
                "provenance must be a ContractDocumentProvenance"
            )
        if not isinstance(self.referenced_documents, tuple):
            raise DomainValidationError("referenced_documents must be a tuple")
        seen_paths: set[str] = set()
        for ref in self.referenced_documents:
            if not isinstance(ref, ReferencedContractDocument):
                raise DomainValidationError(
                    "referenced_documents must contain ReferencedContractDocument"
                )
            if ref.relative_path in seen_paths:
                raise DomainValidationError("duplicate referenced_documents path")
            seen_paths.add(ref.relative_path)
        expected = fingerprint_contract_document(
            self.raw_bytes, self.referenced_documents
        )
        if self.content_fingerprint != expected:
            raise DomainValidationError(
                "content_fingerprint must match fingerprint_contract_document"
            )


def _fingerprint_file_bytes(raw_bytes: bytes) -> str:
    """Per-file content hash via ADR 0012 ``fingerprint_text`` (LF-normalized).

    Non-UTF-8 bytes (UTF-16 YAML, Latin-1, damaged uploads) get a stable
    ``raw:`` + SHA-256 digest so callers can still build inputs and map
    parse failures to ``unknown`` (D5) instead of raising here.
    """
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return "raw:" + hashlib.sha256(raw_bytes).hexdigest()
    return fingerprint_text(text)


def fingerprint_contract_document(
    raw_bytes: bytes,
    referenced_documents: tuple[ReferencedContractDocument, ...] = (),
) -> str:
    """Content fingerprint over primary + companions (ADR 0012 + ADR 0021 D2).

    Each file is hashed with ``fingerprint_text`` (line endings normalized to
    LF). The composite is the SHA-256 of a canonical JSON list of
    ``[path, file_hash]`` pairs (primary path is ``""``), so length-bearing
    structure cannot collide across companion layouts.
    """
    entries: list[list[str]] = [
        ["", _fingerprint_file_bytes(_require_bytes(raw_bytes, "raw_bytes"))]
    ]
    for ref in sorted(referenced_documents, key=lambda item: item.relative_path):
        if not isinstance(ref, ReferencedContractDocument):
            raise DomainValidationError(
                "referenced_documents must contain ReferencedContractDocument"
            )
        entries.append([ref.relative_path, _fingerprint_file_bytes(ref.raw_bytes)])
    encoded = json.dumps(
        entries, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class NormalizedContractSpec:
    """Lossless-capable normalized OpenAPI document ready for comparison."""

    normalized_bytes: bytes
    normalized_format: NormalizedFormat
    openapi_version: str
    fidelity: NormalizationFidelity
    warnings: tuple[str, ...]
    original: ContractDocumentInput
    normalized_fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "normalized_bytes",
            _require_bytes(self.normalized_bytes, "normalized_bytes"),
        )
        if self.normalized_format not in ("openapi_3_0", "openapi_3_1"):
            raise DomainValidationError(
                "normalized_format must be openapi_3_0 or openapi_3_1"
            )
        _require_non_empty_str(self.openapi_version, "openapi_version")
        if not isinstance(self.fidelity, NormalizationFidelity):
            raise DomainValidationError("fidelity must be a NormalizationFidelity")
        if not isinstance(self.warnings, tuple):
            raise DomainValidationError("warnings must be a tuple of strings")
        for warning in self.warnings:
            if not isinstance(warning, str):
                raise DomainValidationError("warnings must contain only strings")
        if not isinstance(self.original, ContractDocumentInput):
            raise DomainValidationError("original must be a ContractDocumentInput")
        _require_non_empty_str(self.normalized_fingerprint, "normalized_fingerprint")


@dataclass(frozen=True, slots=True)
class NormalizationSuccess:
    """Lossless normalization result; comparison is permitted."""

    spec: NormalizedContractSpec

    def __post_init__(self) -> None:
        if not isinstance(self.spec, NormalizedContractSpec):
            raise DomainValidationError("spec must be a NormalizedContractSpec")
        if self.spec.fidelity not in _LOSSLESS_FIDELITIES:
            raise DomainValidationError(
                "NormalizationSuccess requires fidelity exact or equivalent"
            )


@dataclass(frozen=True, slots=True)
class NormalizationFailure:
    """Normalization refused; map to evidence via ADR 0021 D5."""

    code: NormalizationFailureCode
    message: str
    input_fingerprint: str
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.code, NormalizationFailureCode):
            raise DomainValidationError("code must be a NormalizationFailureCode")
        _require_non_empty_str(self.message, "message")
        _require_non_empty_str(self.input_fingerprint, "input_fingerprint")
        if not isinstance(self.warnings, tuple):
            raise DomainValidationError("warnings must be a tuple of strings")
        for warning in self.warnings:
            if not isinstance(warning, str):
                raise DomainValidationError("warnings must contain only strings")


@dataclass(frozen=True, slots=True)
class ContractChangeItem:
    """One labelled change finding inside evidence."""

    change_id: str
    location: str
    classification: CompatibilityClassification
    severity: ItemSeverity
    summary: str
    provenance: str
    category: ChangeCategory | None = None
    operation: str | None = None
    field_path: str | None = None
    previous_value: str | None = None
    new_value: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.change_id, "change_id")
        _require_non_empty_str(self.location, "location")
        if not isinstance(self.classification, CompatibilityClassification):
            raise DomainValidationError(
                "classification must be a CompatibilityClassification"
            )
        if self.severity not in ("err", "warn", "info", "unknown"):
            raise DomainValidationError(
                "severity must be err|warn|info|unknown"
            )
        _require_non_empty_str(self.summary, "summary")
        _require_non_empty_str(self.provenance, "provenance")
        if self.category is not None and not isinstance(self.category, ChangeCategory):
            raise DomainValidationError("category must be a ChangeCategory when set")
        object.__setattr__(
            self, "operation", _optional_non_empty(self.operation, "operation")
        )
        object.__setattr__(
            self, "field_path", _optional_non_empty(self.field_path, "field_path")
        )
        object.__setattr__(
            self,
            "previous_value",
            _optional_truncated(self.previous_value, "previous_value"),
        )
        object.__setattr__(
            self, "new_value", _optional_truncated(self.new_value, "new_value")
        )


@dataclass(frozen=True, slots=True)
class ContractChangeEvidence:
    """Sole comparison (and mapped failure) result shape (ADR 0021 D3/D7)."""

    baseline_fingerprint: str
    candidate_fingerprint: str
    classification: CompatibilityClassification
    change_status: ChangeStatus
    completeness: Completeness
    detector: str
    reason_code: UnknownReasonCode | None = None
    changes: tuple[ContractChangeItem, ...] = ()
    direction: Literal["baseline_to_candidate"] = "baseline_to_candidate"
    engine_name: str | None = None
    engine_version: str | None = None
    normalization_warnings: tuple[str, ...] = ()
    comparison_limitations: tuple[str, ...] = ()
    failed_side: FailedSide | None = None
    failure_message: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.baseline_fingerprint, "baseline_fingerprint")
        _require_non_empty_str(self.candidate_fingerprint, "candidate_fingerprint")
        if self.direction != "baseline_to_candidate":
            raise DomainValidationError(
                "direction must be baseline_to_candidate"
            )
        if not isinstance(self.classification, CompatibilityClassification):
            raise DomainValidationError(
                "classification must be a CompatibilityClassification"
            )
        if not isinstance(self.change_status, ChangeStatus):
            raise DomainValidationError("change_status must be a ChangeStatus")
        if not isinstance(self.completeness, Completeness):
            raise DomainValidationError("completeness must be a Completeness")
        _require_non_empty_str(self.detector, "detector")
        if self.reason_code is not None and not isinstance(
            self.reason_code, UnknownReasonCode
        ):
            raise DomainValidationError(
                "reason_code must be an UnknownReasonCode when set"
            )
        if not isinstance(self.changes, tuple):
            raise DomainValidationError("changes must be a tuple")
        for item in self.changes:
            if not isinstance(item, ContractChangeItem):
                raise DomainValidationError(
                    "changes must contain ContractChangeItem values"
                )
        self._validate_gate_a_fields()
        self._validate_invariants()

    def _validate_gate_a_fields(self) -> None:
        name_set = self.engine_name is not None
        version_set = self.engine_version is not None
        if name_set != version_set:
            raise DomainValidationError(
                "engine_name and engine_version must both be set or both be None"
            )
        if name_set:
            object.__setattr__(
                self,
                "engine_name",
                _require_non_empty_str(self.engine_name, "engine_name"),
            )
            object.__setattr__(
                self,
                "engine_version",
                _require_non_empty_str(self.engine_version, "engine_version"),
            )
            expected = f"{self.engine_name}@{self.engine_version}"
            if self.detector != expected:
                raise DomainValidationError(
                    "detector must be engine_name@engine_version when engine fields are set"
                )
        _require_string_tuple(self.normalization_warnings, "normalization_warnings")
        _require_string_tuple(self.comparison_limitations, "comparison_limitations")
        if self.failed_side is not None and self.failed_side not in (
            "baseline",
            "candidate",
            "both",
            "engine",
        ):
            raise DomainValidationError(
                "failed_side must be baseline|candidate|both|engine when set"
            )
        if self.failure_message is not None:
            object.__setattr__(
                self,
                "failure_message",
                _require_non_empty_str(self.failure_message, "failure_message"),
            )
        if self.failed_side is not None:
            if self.classification is not CompatibilityClassification.UNKNOWN:
                raise DomainValidationError(
                    "failed_side requires classification=unknown"
                )
            if self.failure_message is None:
                raise DomainValidationError(
                    "failed_side requires a non-empty failure_message"
                )
        elif self.classification is not CompatibilityClassification.UNKNOWN:
            if self.failure_message is not None:
                raise DomainValidationError(
                    "failure_message requires failed_side or unknown classification"
                )

    def _validate_invariants(self) -> None:
        cls = self.classification
        status = self.change_status
        complete = self.completeness
        reason = self.reason_code
        has_breaking_item = any(
            item.classification is CompatibilityClassification.BREAKING
            for item in self.changes
        )
        has_unknown_item = any(
            item.classification is CompatibilityClassification.UNKNOWN
            for item in self.changes
        )

        if has_breaking_item and cls is not CompatibilityClassification.BREAKING:
            raise DomainValidationError(
                "breaking items require classification=breaking"
            )
        if has_unknown_item and cls is CompatibilityClassification.NON_BREAKING:
            raise DomainValidationError(
                "non_breaking evidence must not contain unknown items"
            )

        if cls is CompatibilityClassification.UNKNOWN:
            if reason is None:
                raise DomainValidationError(
                    "unknown classification requires reason_code"
                )
            if status is not ChangeStatus.UNKNOWN:
                raise DomainValidationError(
                    "unknown classification requires change_status=unknown"
                )
        else:
            if reason is not None:
                raise DomainValidationError(
                    "reason_code is only valid with unknown classification"
                )

        if cls is CompatibilityClassification.NON_BREAKING:
            if status not in (ChangeStatus.CHANGED, ChangeStatus.UNCHANGED):
                raise DomainValidationError(
                    "non_breaking requires change_status changed or unchanged"
                )
            if complete is not Completeness.COMPLETE:
                raise DomainValidationError(
                    "non_breaking requires completeness=complete"
                )

        if cls is CompatibilityClassification.BREAKING:
            if status is not ChangeStatus.CHANGED:
                raise DomainValidationError(
                    "breaking requires change_status=changed"
                )
            if complete not in (Completeness.COMPLETE, Completeness.INCOMPLETE):
                raise DomainValidationError("breaking completeness invalid")
            if not has_breaking_item:
                raise DomainValidationError(
                    "breaking requires at least one breaking item"
                )

        if status is ChangeStatus.UNCHANGED:
            if cls is not CompatibilityClassification.NON_BREAKING:
                raise DomainValidationError(
                    "unchanged requires classification=non_breaking"
                )
            if self.changes:
                raise DomainValidationError(
                    "unchanged evidence must not contain change items"
                )
            if complete is not Completeness.COMPLETE:
                raise DomainValidationError(
                    "unchanged requires completeness=complete"
                )
            if self.baseline_fingerprint != self.candidate_fingerprint:
                raise DomainValidationError(
                    "unchanged requires equal baseline and candidate fingerprints"
                )

        if status is ChangeStatus.CHANGED:
            if cls not in (
                CompatibilityClassification.BREAKING,
                CompatibilityClassification.NON_BREAKING,
            ):
                raise DomainValidationError(
                    "changed requires breaking or non_breaking classification"
                )
            if not self.changes:
                raise DomainValidationError(
                    "changed requires at least one change item"
                )

        if status is ChangeStatus.UNKNOWN:
            if cls is not CompatibilityClassification.UNKNOWN:
                raise DomainValidationError(
                    "change_status=unknown requires classification=unknown"
                )

        if complete is Completeness.INCOMPLETE:
            if cls not in (
                CompatibilityClassification.BREAKING,
                CompatibilityClassification.UNKNOWN,
            ):
                raise DomainValidationError(
                    "incomplete completeness forbids non_breaking"
                )


_NORMALIZATION_TO_EVIDENCE: dict[
    NormalizationFailureCode,
    tuple[CompatibilityClassification, UnknownReasonCode, ChangeStatus, Completeness],
] = {
    NormalizationFailureCode.NORMALIZATION_LOSS: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.NORMALIZATION_LOSS,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.UNSUPPORTED_VERSION: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_VERSION,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.UNSUPPORTED_FEATURE: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_FEATURE,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.CONVERSION_REQUIRED: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_FEATURE,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.INVALID_SPEC: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.COMPARISON_FAILED,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.PARSE_ERROR: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.COMPARISON_FAILED,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
}


def evidence_from_normalization_failure(
    failure: NormalizationFailure,
    *,
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    detector: str = "orchestration",
    failed_side: FailedSide | None = None,
) -> ContractChangeEvidence:
    """Map a normalization failure to evidence (ADR 0021 D5).

    Engine identity stays unset (orchestration path). ``failure.message`` is
    copied to ``failure_message`` so conversion-required stays distinguishable
    from a generic unsupported feature. ``failed_side`` is set only when the
    caller knows which document failed.
    """
    if not isinstance(failure, NormalizationFailure):
        raise DomainValidationError("failure must be a NormalizationFailure")
    if detector != "orchestration":
        raise DomainValidationError(
            "normalization-mapped evidence must use detector=orchestration"
        )
    classification, reason, status, completeness = _NORMALIZATION_TO_EVIDENCE[
        failure.code
    ]
    return ContractChangeEvidence(
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_fingerprint,
        classification=classification,
        reason_code=reason,
        change_status=status,
        completeness=completeness,
        detector=detector,
        changes=(),
        engine_name=None,
        engine_version=None,
        normalization_warnings=failure.warnings,
        failed_side=failed_side,
        failure_message=failure.message,
    )


def rollup_evidence(
    *,
    baseline_fingerprint: str,
    candidate_fingerprint: str,
    changes: tuple[ContractChangeItem, ...],
    completeness: Completeness,
    detector: str,
    unsuccessful_reason: UnknownReasonCode | None = None,
    engine_name: str | None = None,
    engine_version: str | None = None,
    normalization_warnings: tuple[str, ...] = (),
    comparison_limitations: tuple[str, ...] = (),
    failed_side: FailedSide | None = None,
    failure_message: str | None = None,
) -> ContractChangeEvidence:
    """Apply overall rollup rules (ADR 0021 D7).

    Breaking findings clear ``failed_side`` (successful breaking evidence must
    not carry a failure side). Unknown outcomes keep the supplied side and
    message.
    """
    if unsuccessful_reason is not None and unsuccessful_reason not in (
        UnknownReasonCode.COMPARISON_FAILED,
        UnknownReasonCode.INCOMPLETE_COMPARISON,
        UnknownReasonCode.EXTERNAL_REF_UNRESOLVED,
        UnknownReasonCode.UNCONFIRMED_CHANGE,
        UnknownReasonCode.UNSUPPORTED_VERSION,
        UnknownReasonCode.UNSUPPORTED_FEATURE,
        UnknownReasonCode.NORMALIZATION_LOSS,
    ):
        raise DomainValidationError("unsuccessful_reason is not a known code")

    breaking = tuple(
        item
        for item in changes
        if item.classification is CompatibilityClassification.BREAKING
    )
    if breaking:
        # Breaking findings stay breaking, but any unsuccessful reason other
        # than unconfirmed_change forces incomplete (failed/truncated run).
        rolled_completeness = completeness
        if (
            unsuccessful_reason is not None
            and unsuccessful_reason is not UnknownReasonCode.UNCONFIRMED_CHANGE
        ):
            rolled_completeness = Completeness.INCOMPLETE
        return ContractChangeEvidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=rolled_completeness,
            detector=detector,
            changes=changes,
            engine_name=engine_name,
            engine_version=engine_version,
            normalization_warnings=normalization_warnings,
            comparison_limitations=comparison_limitations,
        )

    has_unknown_item = any(
        item.classification is CompatibilityClassification.UNKNOWN
        for item in changes
    )
    if (
        unsuccessful_reason is None
        and completeness is Completeness.COMPLETE
        and has_unknown_item
    ):
        unsuccessful_reason = UnknownReasonCode.UNCONFIRMED_CHANGE

    if unsuccessful_reason is not None or completeness is Completeness.INCOMPLETE:
        reason = unsuccessful_reason or UnknownReasonCode.INCOMPLETE_COMPARISON
        return ContractChangeEvidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=reason,
            change_status=ChangeStatus.UNKNOWN,
            completeness=completeness
            if completeness is Completeness.INCOMPLETE
            else Completeness.COMPLETE,
            detector=detector,
            changes=changes,
            engine_name=engine_name,
            engine_version=engine_version,
            normalization_warnings=normalization_warnings,
            comparison_limitations=comparison_limitations,
            failed_side=failed_side,
            failure_message=failure_message,
        )

    if changes:
        return ContractChangeEvidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector=detector,
            changes=changes,
            engine_name=engine_name,
            engine_version=engine_version,
            normalization_warnings=normalization_warnings,
            comparison_limitations=comparison_limitations,
        )

    # Empty engine diff with differing fingerprints is unconfirmed, not identity.
    if baseline_fingerprint != candidate_fingerprint:
        return ContractChangeEvidence(
            baseline_fingerprint=baseline_fingerprint,
            candidate_fingerprint=candidate_fingerprint,
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=UnknownReasonCode.UNCONFIRMED_CHANGE,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            detector=detector,
            changes=(),
            engine_name=engine_name,
            engine_version=engine_version,
            normalization_warnings=normalization_warnings,
            comparison_limitations=comparison_limitations,
            failed_side=failed_side,
            failure_message=failure_message,
        )

    return ContractChangeEvidence(
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_fingerprint,
        classification=CompatibilityClassification.NON_BREAKING,
        change_status=ChangeStatus.UNCHANGED,
        completeness=Completeness.COMPLETE,
        detector=detector,
        changes=(),
        engine_name=engine_name,
        engine_version=engine_version,
        normalization_warnings=normalization_warnings,
        comparison_limitations=comparison_limitations,
    )
