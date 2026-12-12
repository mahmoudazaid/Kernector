"""Workspace identity value objects and slug helpers (#592 / ADR 0006).

Domain types validate *shape* only. Rejecting client-supplied UUID as
authoritative identity is an application/API trust-boundary concern (#597).
These value objects cannot determine whether a UUID originated from a client.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

_STRICT_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_LEGACY_SLUG = re.compile(r"[A-Za-z0-9_-]+")
_CANONICAL_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
_MAX_SLUG_LENGTH = 64
_MAX_NAME_LENGTH = 128
_CONTROL_OR_NEWLINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DEFAULT_SLUG_BASE = "workspace"
_DEFAULT_MAX_ATTEMPTS = 1000

# Empty until a real static route exists directly under /w/ (ADR 0006).
RESERVED_WORKSPACE_SLUGS_UNDER_W: frozenset[str] = frozenset()


class WorkspaceIdentityError(ValueError):
    """Raised when a workspace identity value fails validation."""


class WorkspaceSlugConflictError(WorkspaceIdentityError):
    """Raised when an explicit or generated slug conflicts with occupied set."""


class WorkspaceSlugGenerationExhausted(WorkspaceIdentityError):
    """Raised when automatic slug generation exceeds the attempt bound."""


@dataclass(frozen=True, slots=True)
class WorkspaceUuid:
    """RFC 9562 UUIDv4 in canonical lowercase hyphenated form."""

    value: str

    def __post_init__(self) -> None:
        _require_workspace_uuid_string(self.value)


@dataclass(frozen=True, slots=True)
class WorkspaceSlug:
    """Strict new-workspace slug (lowercase, hyphen-separated)."""

    value: str

    def __post_init__(self) -> None:
        _require_strict_slug(self.value)


@dataclass(frozen=True, slots=True)
class WorkspaceName:
    """Display name for a workspace (1–128 chars, no controls)."""

    value: str

    def __post_init__(self) -> None:
        _require_workspace_name_string(self.value)

    @classmethod
    def parse(cls, raw: object) -> WorkspaceName:
        """Strip and validate a workspace display name."""
        if not isinstance(raw, str):
            raise WorkspaceIdentityError(
                f"name must be a string, got {type(raw).__name__}"
            )
        cleaned = raw.strip()
        _require_workspace_name_string(cleaned)
        return cls(cleaned)


def new_workspace_uuid() -> WorkspaceUuid:
    """Mint a backend-only RFC 9562 UUIDv4 (canonical lowercase form)."""
    return WorkspaceUuid(str(uuid.uuid4()))


def parse_workspace_uuid(raw: object) -> WorkspaceUuid:
    """Parse a canonical RFC 9562 UUIDv4 string into ``WorkspaceUuid``.

    Does not mint identities. Validates representation only; does not assert
    provenance (client vs backend).
    """
    if not isinstance(raw, str):
        raise WorkspaceIdentityError(
            f"workspace_uuid must be a string, got {type(raw).__name__}"
        )
    return WorkspaceUuid(raw)


def parse_workspace_slug(raw: object) -> WorkspaceSlug:
    """Parse a strict new-workspace slug."""
    if not isinstance(raw, str):
        raise WorkspaceIdentityError(
            f"workspace_slug must be a string, got {type(raw).__name__}"
        )
    return WorkspaceSlug(raw)


def accept_legacy_workspace_slug(raw: object) -> str:
    """Accept a legacy ``workspace_id`` shape for census/migration only.

    Preserves the value byte-for-byte (no case fold, no underscore rewrite).
    """
    if not isinstance(raw, str):
        raise WorkspaceIdentityError(
            f"legacy workspace slug must be a string, got {type(raw).__name__}"
        )
    if (
        not raw
        or len(raw) > _MAX_SLUG_LENGTH
        or not _LEGACY_SLUG.fullmatch(raw)
    ):
        raise WorkspaceIdentityError(
            "legacy workspace slug must fullmatch [A-Za-z0-9_-]+ "
            f"and be at most {_MAX_SLUG_LENGTH} characters"
        )
    return raw


def is_reserved_workspace_slug(slug: str) -> bool:
    """Return whether *slug* is reserved under the ``/w/`` namespace policy."""
    return slug in RESERVED_WORKSPACE_SLUGS_UNDER_W


def workspace_slug_conflicts_with_occupied(
    candidate: str, occupied: AbstractSet[str]
) -> bool:
    """Return True if *candidate* collides exactly or by ASCII case-fold.

    Used so new strict slugs cannot introduce ambiguous lookups against
    migrated legacy mixed-case slugs. Exact match and case-folded match both
    count. Lookup at resolve time remains case-sensitive / byte-exact.
    """
    folded = candidate.casefold()
    for existing in occupied:
        if existing == candidate or existing.casefold() == folded:
            return True
    return False


def slugify_workspace_name(name: str) -> str:
    """Derive a strict slug base from a display name (NFKC pipeline).

    Sequence: NFKC → casefold → strip combining marks → non-alnum to hyphen →
    collapse/trim hyphens → empty→``workspace`` → truncate ≤64 without edge
    hyphens → validate strict.
    """
    if not isinstance(name, str):
        raise WorkspaceIdentityError(
            f"name must be a string, got {type(name).__name__}"
        )
    normalized = unicodedata.normalize("NFKC", name)
    lowered = normalized.casefold()
    without_marks = "".join(
        char
        for char in unicodedata.normalize("NFD", lowered)
        if not unicodedata.combining(char)
    )
    ascii_approx = without_marks.encode("ascii", "ignore").decode("ascii")
    hyphenated = _NON_ALNUM.sub("-", ascii_approx)
    collapsed = re.sub(r"-{2,}", "-", hyphenated).strip("-")
    if not collapsed:
        collapsed = _DEFAULT_SLUG_BASE
    truncated = _truncate_strict_base(collapsed, _MAX_SLUG_LENGTH)
    _require_strict_slug(truncated)
    return truncated


def generate_unique_workspace_slug(
    *,
    name: str,
    occupied: AbstractSet[str],
    explicit: str | None = None,
    max_attempts: int = _DEFAULT_MAX_ATTEMPTS,
) -> WorkspaceSlug:
    """Return a unique strict slug for create helpers.

    Explicit slugs are validated for format, reserved policy, and occupied
    conflicts, then returned unchanged (never silently rewritten). Conflicts
    raise ``WorkspaceSlugConflictError`` / ``WorkspaceIdentityError``.
    Automatic generation slugifies *name* and appends ``-2``, ``-3``, … while
    respecting reserved names and case-fold conflicts with *occupied*.
    """
    if explicit is not None:
        slug = parse_workspace_slug(explicit)
        if is_reserved_workspace_slug(slug.value):
            raise WorkspaceIdentityError(
                "workspace_slug is reserved under /w/"
            )
        if workspace_slug_conflicts_with_occupied(slug.value, occupied):
            raise WorkspaceSlugConflictError(
                "workspace_slug conflicts with an occupied slug"
            )
        return slug

    base = slugify_workspace_name(name)
    if max_attempts < 1:
        raise WorkspaceSlugGenerationExhausted(
            "workspace slug generation exhausted (max_attempts < 1)"
        )

    for attempt in range(max_attempts):
        if attempt == 0:
            candidate = base
        else:
            suffix = str(attempt + 1)  # -2 on first collision (attempt==1)
            candidate = _fit_base_with_suffix(base, suffix)

        if is_reserved_workspace_slug(candidate):
            continue
        if workspace_slug_conflicts_with_occupied(candidate, occupied):
            continue
        return WorkspaceSlug(candidate)

    raise WorkspaceSlugGenerationExhausted(
        f"workspace slug generation exhausted after {max_attempts} attempts"
    )


def _fit_base_with_suffix(base: str, suffix: str) -> str:
    """Build ``base-suffix`` ≤64, truncating base and trimming edge hyphens."""
    separator = "-"
    budget = _MAX_SLUG_LENGTH - len(separator) - len(suffix)
    if budget < 1:
        # Extremely long suffix edge: still produce a strict candidate
        trimmed_suffix = suffix[-(_MAX_SLUG_LENGTH - 2) :]
        return _truncate_strict_base(f"w-{trimmed_suffix}", _MAX_SLUG_LENGTH)
    trimmed_base = _truncate_strict_base(base, budget)
    return f"{trimmed_base}{separator}{suffix}"


def _truncate_strict_base(value: str, max_length: int) -> str:
    if len(value) <= max_length:
        result = value
    else:
        result = value[:max_length]
    result = result.strip("-")
    if not result:
        result = _DEFAULT_SLUG_BASE
        if len(result) > max_length:
            result = result[:max_length].strip("-") or "w"
    return result


def _require_workspace_uuid_string(value: str) -> None:
    if not isinstance(value, str) or not _CANONICAL_UUID.fullmatch(value):
        raise WorkspaceIdentityError(
            "workspace_uuid must be a canonical lowercase RFC 9562 UUIDv4"
        )
    parsed = uuid.UUID(value)
    if parsed.version != 4 or parsed.variant != uuid.RFC_4122:
        raise WorkspaceIdentityError(
            "workspace_uuid must be a canonical lowercase RFC 9562 UUIDv4"
        )
    if str(parsed) != value:
        raise WorkspaceIdentityError(
            "workspace_uuid must be a canonical lowercase RFC 9562 UUIDv4"
        )


def _require_strict_slug(value: str) -> None:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > _MAX_SLUG_LENGTH
        or not _STRICT_SLUG.fullmatch(value)
    ):
        raise WorkspaceIdentityError(
            "workspace_slug must fullmatch [a-z0-9]+(?:-[a-z0-9]+)* "
            f"and be at most {_MAX_SLUG_LENGTH} characters"
        )


def _require_workspace_name_string(value: str) -> None:
    if not isinstance(value, str):
        raise WorkspaceIdentityError(
            f"name must be a string, got {type(value).__name__}"
        )
    if not value:
        raise WorkspaceIdentityError("name is required")
    if len(value) > _MAX_NAME_LENGTH:
        raise WorkspaceIdentityError(
            f"name must be at most {_MAX_NAME_LENGTH} characters"
        )
    if _CONTROL_OR_NEWLINE.search(value):
        raise WorkspaceIdentityError(
            "name must not contain control or newline characters"
        )
