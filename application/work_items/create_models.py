"""Provider-neutral work-item creation contract (#648).

Frozen models for create payloads, metadata, suggestions, and outcomes.
No provider writes or AI live here — only the shapes validators and later
stories (#651–#655) share.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Literal

from application.work_items.errors import WorkItemConfigurationInputError
from application.work_items.models import (
    MAX_REFERENCE_CHARS,
    AssignableUser,
    ProviderOption,
    Section,
    _reference,
)

ExecutionMode = Literal["kernector_managed", "client_mediated"]
MetadataProvenance = Literal["native_discovery", "client_supplied"]
AllowedValuesMode = Literal["inline", "search_required", "none"]
VerificationSource = Literal[
    "provider_response", "reconciliation", "external_client_report"
]
CreateOutcomeTag = Literal[
    "created",
    "failed",
    "rejected",
    "ambiguous",
    "handed_off",
    "client_reported",
]

MAX_DISPLAY_NAME_CHARS: Final = 256
MAX_TEXT_CHARS: Final = 32_767
MAX_RATIONALE_CHARS: Final = 512
MAX_EVIDENCE_REFS: Final = 16
MAX_SUGGESTION_LABEL_CHARS: Final = 64
MAX_ASSIGNABLE_USERS: Final = 200
MAX_SECTION_ITEMS: Final = 500
MAX_ALLOWED_VALUES: Final = 100
MAX_CLIENT_FIELDS: Final = 200
MAX_CLIENT_METADATA_BYTES: Final = 65_536
MAX_CLIENT_DEPTH: Final = 8
CLIENT_SUPPLIED_SCHEMA_VERSION: Final = 1
_TEXT_ALLOWED_CONTROLS: Final[frozenset[str]] = frozenset({"\n", "\r", "\t"})

_MAPPED_KINDS: Final[frozenset[str]] = frozenset(
    {
        "text",
        "number",
        "date",
        "datetime",
        "user",
        "choice",
        "component",
        "version",
        "multi_choice",
        "multi_component",
        "multi_version",
        "multi_text",
    }
)


@dataclass(frozen=True, slots=True)
class TextValue:
    text: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", _free_text(self.text, "text"))


@dataclass(frozen=True, slots=True)
class NumberValue:
    number: int | float

    def __post_init__(self) -> None:
        if isinstance(self.number, bool) or not isinstance(self.number, int | float):
            raise WorkItemConfigurationInputError("number value must be numeric.")


@dataclass(frozen=True, slots=True)
class DateValue:
    date: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "date", _bounded_text(self.date, "date"))


@dataclass(frozen=True, slots=True)
class DateTimeValue:
    datetime: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "datetime", _bounded_text(self.datetime, "datetime"))


@dataclass(frozen=True, slots=True)
class UserValue:
    provider_key: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "provider_key", _reference(self.provider_key, "user")
        )


@dataclass(frozen=True, slots=True)
class OptionValue:
    provider_key: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "provider_key", _reference(self.provider_key, "option")
        )


@dataclass(frozen=True, slots=True)
class MultiOptionValue:
    provider_keys: tuple[str, ...]

    def __post_init__(self) -> None:
        keys = tuple(_reference(k, "option") for k in self.provider_keys)
        object.__setattr__(self, "provider_keys", keys)


@dataclass(frozen=True, slots=True)
class LabelsValue:
    labels: tuple[str, ...]

    def __post_init__(self) -> None:
        labels = tuple(_bounded_text(label, "label") for label in self.labels)
        object.__setattr__(self, "labels", labels)


FieldValue = (
    TextValue
    | NumberValue
    | DateValue
    | DateTimeValue
    | UserValue
    | OptionValue
    | MultiOptionValue
    | LabelsValue
)


def field_value_compatible(value: object, kind: str) -> bool:
    """Return whether ``value`` is the FieldValue shape for ``kind``."""
    if kind == "text":
        return isinstance(value, TextValue)
    if kind == "number":
        return isinstance(value, NumberValue)
    if kind == "date":
        return isinstance(value, DateValue)
    if kind == "datetime":
        return isinstance(value, DateTimeValue)
    if kind == "user":
        return isinstance(value, UserValue)
    if kind in {"choice", "component", "version"}:
        return isinstance(value, OptionValue)
    if kind in {"multi_choice", "multi_component", "multi_version"}:
        return isinstance(value, MultiOptionValue)
    if kind == "multi_text":
        return isinstance(value, LabelsValue)
    return False


def mapped_field_kind(kind: str) -> bool:
    """True when #648 defines a FieldValue shape for ``kind``."""
    return kind in _MAPPED_KINDS


@dataclass(frozen=True, slots=True)
class RelationshipRequest:
    link_type: str
    target: str
    direction: str | None = None
    comment: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "link_type", _reference(self.link_type, "link_type"))
        object.__setattr__(self, "target", _reference(self.target, "target"))
        if self.direction is not None:
            object.__setattr__(
                self, "direction", _bounded_text(self.direction, "direction")
            )
        if self.comment is not None:
            object.__setattr__(
                self, "comment", _bounded_text(self.comment, "comment", max_chars=256)
            )


@dataclass(frozen=True, slots=True)
class CreateWorkItemPayload:
    """Approved create intent; caller identity stays on ``WorkItemCaller``."""

    provider_kind: str
    project: str
    work_item_type: str
    fields: Mapping[str, FieldValue]
    execution_mode: ExecutionMode
    relationships: tuple[RelationshipRequest, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "provider_kind", _reference(self.provider_kind, "provider_kind")
        )
        object.__setattr__(self, "project", _reference(self.project, "project"))
        object.__setattr__(
            self, "work_item_type", _reference(self.work_item_type, "work_item_type")
        )
        if self.execution_mode not in {"kernector_managed", "client_mediated"}:
            raise WorkItemConfigurationInputError("execution_mode is invalid.")
        frozen_fields = MappingProxyType(dict(self.fields))
        object.__setattr__(self, "fields", frozen_fields)
        object.__setattr__(self, "relationships", tuple(self.relationships))


@dataclass(frozen=True, slots=True)
class CreateFieldSpec:
    """One create field with neutral allowed-value truncation."""

    provider_key: str
    display_name: str
    kind: str
    required: bool = False
    has_default: bool = False
    allowed_values: tuple[ProviderOption, ...] | None = None
    allowed_values_mode: AllowedValuesMode = "none"
    allowed_values_truncated: bool = False
    custom: bool = False
    is_assignee: bool = False


@dataclass(frozen=True, slots=True)
class CreateMetadata:
    """Normalized create metadata from native discovery or client_supplied v1."""

    provenance: MetadataProvenance
    provider_kind: str
    project: str
    work_item_type: str
    work_item_types: Section[ProviderOption]
    fields: Section[CreateFieldSpec]
    assignable_users: Section[AssignableUser]
    components: Section[ProviderOption]
    link_types: Section[ProviderOption]
    relationships_supported: bool = True
    schema_version: int | None = None

    def __post_init__(self) -> None:
        if self.provenance not in {"native_discovery", "client_supplied"}:
            raise WorkItemConfigurationInputError("provenance is invalid.")
        if self.provenance == "client_supplied" and self.schema_version is None:
            raise WorkItemConfigurationInputError(
                "client_supplied metadata requires schema_version."
            )
        object.__setattr__(
            self, "provider_kind", _reference(self.provider_kind, "provider_kind")
        )
        object.__setattr__(self, "project", _reference(self.project, "project"))
        object.__setattr__(
            self, "work_item_type", _reference(self.work_item_type, "work_item_type")
        )


@dataclass(frozen=True, slots=True)
class FieldSuggestion:
    field_key: str
    proposed: FieldValue | None
    needs_input: bool
    evidence_refs: tuple[str, ...] = ()
    rationale: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "field_key", _reference(self.field_key, "field_key"))
        if self.needs_input == (self.proposed is not None):
            raise ValueError("needs_input is true only when there is no proposed value.")
        if len(self.evidence_refs) > MAX_EVIDENCE_REFS:
            raise WorkItemConfigurationInputError("too many evidence refs.")
        refs = tuple(
            _bounded_text(ref, "evidence", max_chars=MAX_REFERENCE_CHARS)
            for ref in self.evidence_refs
        )
        object.__setattr__(self, "evidence_refs", refs)
        if len(self.rationale) > MAX_RATIONALE_CHARS:
            raise WorkItemConfigurationInputError("rationale is too long.")


@dataclass(frozen=True, slots=True)
class CreateValidationIssue:
    field_key: str | None
    code: str


@dataclass(frozen=True, slots=True)
class CreateValidationReport:
    issues: tuple[CreateValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(_is_blocking(issue.code) for issue in self.issues)

    @property
    def blocking_issues(self) -> tuple[CreateValidationIssue, ...]:
        return tuple(issue for issue in self.issues if _is_blocking(issue.code))

    def raise_if_invalid(self) -> None:
        from application.work_items.errors import (
            CreateValidationFailedError,
            MetadataInsufficientError,
            UnsupportedWorkItemTypeError,
        )

        if self.is_valid:
            return
        codes = {issue.code for issue in self.blocking_issues}
        if "unsupported_work_item_type" in codes and len(codes) == 1:
            raise UnsupportedWorkItemTypeError(issues=self.issues)
        if "metadata_insufficient" in codes and not (
            codes - {"metadata_insufficient"}
        ):
            raise MetadataInsufficientError(issues=self.issues)
        raise CreateValidationFailedError(issues=self.issues)


@dataclass(frozen=True, slots=True)
class CreateOutcome:
    """Tagged create result; only ``created`` can be verified success."""

    tag: CreateOutcomeTag
    identifier: str | None = None
    url: str | None = None
    verification_source: VerificationSource | None = None
    claimed_identifier: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.tag == "created":
            if not self.identifier or not str(self.identifier).strip():
                raise ValueError("created outcome requires identifier.")
            if self.verification_source not in {
                "provider_response",
                "reconciliation",
                "external_client_report",
            }:
                raise ValueError("created outcome requires verification_source.")
        elif self.tag == "client_reported":
            if self.verification_source is not None:
                raise ValueError("client_reported cannot carry verification_source.")
        elif self.identifier is not None and self.tag != "handed_off":
            # handed_off may carry a pending external id later; others must not
            # look like verified creates.
            pass

    @classmethod
    def created(
        cls,
        *,
        identifier: str,
        url: str | None,
        verification_source: VerificationSource,
    ) -> CreateOutcome:
        return cls(
            tag="created",
            identifier=identifier,
            url=url,
            verification_source=verification_source,
        )

    @classmethod
    def failed(cls, *, detail: str | None = None) -> CreateOutcome:
        return cls(tag="failed", detail=detail)

    @classmethod
    def rejected(cls, *, detail: str | None = None) -> CreateOutcome:
        return cls(tag="rejected", detail=detail)

    @classmethod
    def ambiguous(cls, *, detail: str | None = None) -> CreateOutcome:
        return cls(tag="ambiguous", detail=detail)

    @classmethod
    def handed_off(cls, *, detail: str | None = None) -> CreateOutcome:
        return cls(tag="handed_off", detail=detail)

    @classmethod
    def client_reported(cls, *, claimed_identifier: str | None) -> CreateOutcome:
        return cls(tag="client_reported", claimed_identifier=claimed_identifier)


def is_verified_success(outcome: CreateOutcome) -> bool:
    """True only for a ``created`` outcome with identifier and verification."""
    return (
        outcome.tag == "created"
        and bool(outcome.identifier)
        and outcome.verification_source is not None
    )


_NON_BLOCKING_CODES: Final[frozenset[str]] = frozenset({"unverified_value"})


def _is_blocking(code: str) -> bool:
    return code not in _NON_BLOCKING_CODES


def _bounded_text(value: str, label: str, *, max_chars: int = MAX_REFERENCE_CHARS) -> str:
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned or len(cleaned) > max_chars or not cleaned.isprintable():
        raise WorkItemConfigurationInputError(f"{label} is required and must be short text.")
    return cleaned


def _free_text(value: str, label: str, *, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Bound free-form field text; newlines and tabs are allowed."""
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned or len(cleaned) > max_chars:
        raise WorkItemConfigurationInputError(f"{label} is required and must be bounded text.")
    if any(
        (ord(ch) < 32 and ch not in _TEXT_ALLOWED_CONTROLS) or ord(ch) == 127
        for ch in cleaned
    ):
        raise WorkItemConfigurationInputError(f"{label} is required and must be bounded text.")
    return cleaned
