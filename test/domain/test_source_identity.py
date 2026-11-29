"""Unit tests for durable connector source identity."""

from datetime import UTC, datetime, timedelta

import pytest

from domain.errors import DomainValidationError
from domain.knowledge import SourceIdentity, SourceReference, SourceType

BLANK = ["", "   ", "\n"]
FIRST = datetime(2024, 1, 1, tzinfo=UTC)
LATER = FIRST + timedelta(hours=1)


def _reference(source_id: str = "drive-file-1") -> SourceReference:
    return SourceReference(source_id, SourceType.GOOGLE_DRIVE)


def _identity(**overrides: object) -> SourceIdentity:
    values: dict[str, object] = {
        "reference": _reference(),
        "connector_id": "conn-1",
        "scope": "gdrive:root:folder1",
        "external_id": "gdrive:file:abc",
        "locator": "notes.txt",
        "state": "active",
        "first_seen_at": FIRST,
        "last_seen_at": LATER,
        "removed_at": None,
    }
    values.update(overrides)
    return SourceIdentity(**values)  # type: ignore[arg-type]


def test_active_source_identity_is_accepted() -> None:
    identity = _identity()
    assert identity.reference.source_id == "drive-file-1"
    assert identity.connector_id == "conn-1"
    assert identity.scope == "gdrive:root:folder1"
    assert identity.external_id == "gdrive:file:abc"
    assert identity.locator == "notes.txt"
    assert identity.state == "active"
    assert identity.removed_at is None


def test_removed_source_identity_requires_removed_at() -> None:
    identity = _identity(state="removed", removed_at=LATER)
    assert identity.state == "removed"
    assert identity.removed_at == LATER


def test_active_source_identity_rejects_removed_at() -> None:
    with pytest.raises(DomainValidationError, match="removed_at"):
        _identity(state="active", removed_at=LATER)


def test_removed_source_identity_rejects_missing_removed_at() -> None:
    with pytest.raises(DomainValidationError, match="removed_at"):
        _identity(state="removed", removed_at=None)


def test_source_identity_allows_null_external_id() -> None:
    identity = _identity(external_id=None)
    assert identity.external_id is None


def test_source_identity_rejects_unknown_state() -> None:
    with pytest.raises(DomainValidationError, match="state"):
        _identity(state="archived")


def test_source_identity_rejects_last_seen_before_first_seen() -> None:
    with pytest.raises(DomainValidationError, match="last_seen_at"):
        _identity(first_seen_at=LATER, last_seen_at=FIRST)


@pytest.mark.parametrize("field_name", ["connector_id", "scope", "locator"])
@pytest.mark.parametrize("blank", BLANK)
def test_source_identity_rejects_blank_required_text(
    field_name: str, blank: str
) -> None:
    with pytest.raises(DomainValidationError, match=field_name):
        _identity(**{field_name: blank})


@pytest.mark.parametrize("blank", BLANK)
def test_source_identity_rejects_blank_external_id(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="external_id"):
        _identity(external_id=blank)


def test_source_identity_rejects_naive_timestamps() -> None:
    naive = datetime(2024, 1, 1)
    with pytest.raises(DomainValidationError, match="first_seen_at"):
        _identity(first_seen_at=naive)
