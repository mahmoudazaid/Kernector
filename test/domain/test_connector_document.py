"""Unit tests for provider-neutral connector document contracts."""

import pytest

from domain.errors import DomainValidationError
from domain.knowledge import ConnectorDocument, SourceReference, SourceType

BLANK = ["", "   ", "\n"]


def _reference(source_id: str = "drive-file-1") -> SourceReference:
    return SourceReference(source_id, SourceType.GOOGLE_DRIVE)


def test_valid_connector_document_is_accepted() -> None:
    extra = {"mime_type": "text/plain"}
    document = ConnectorDocument(
        reference=_reference(),
        file_name="notes.txt",
        revision="42",
        extra=extra,
    )
    assert document.reference.source_id == "drive-file-1"
    assert document.file_name == "notes.txt"
    assert document.revision == "42"
    assert document.extra == extra
    assert document.source_id == "drive-file-1"


def test_connector_document_source_id_projects_from_reference() -> None:
    document = ConnectorDocument(
        reference=_reference("file-abc"),
        file_name="guide.md",
        revision="7",
    )
    assert document.source_id == "file-abc"


def test_connector_document_extra_defaults_empty() -> None:
    document = ConnectorDocument(
        reference=_reference(),
        file_name="guide.md",
        revision="1",
    )
    assert document.extra == {}


def test_connector_document_rejects_non_reference() -> None:
    with pytest.raises(DomainValidationError, match="reference"):
        ConnectorDocument(
            reference="file-1",  # type: ignore[arg-type]
            file_name="guide.md",
            revision="1",
        )


@pytest.mark.parametrize("blank", BLANK)
def test_connector_document_rejects_blank_file_name(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="file_name"):
        ConnectorDocument(
            reference=_reference(),
            file_name=blank,
            revision="1",
        )


@pytest.mark.parametrize("blank", BLANK)
def test_connector_document_rejects_blank_revision(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="revision"):
        ConnectorDocument(
            reference=_reference(),
            file_name="guide.md",
            revision=blank,
        )


def test_source_type_includes_google_drive() -> None:
    assert SourceType.GOOGLE_DRIVE == "google_drive"


def test_connector_document_content_hash_defaults_to_none() -> None:
    document = ConnectorDocument(
        reference=_reference(),
        file_name="guide.md",
        revision="1",
    )
    assert document.content_hash is None


def test_connector_document_accepts_provider_content_hash() -> None:
    document = ConnectorDocument(
        reference=_reference(),
        file_name="guide.md",
        revision="2",
        content_hash="9f1",
    )
    assert document.content_hash == "9f1"


@pytest.mark.parametrize("blank", BLANK)
def test_connector_document_rejects_blank_content_hash(blank: str) -> None:
    with pytest.raises(DomainValidationError, match="content_hash"):
        ConnectorDocument(
            reference=_reference(),
            file_name="guide.md",
            revision="1",
            content_hash=blank,
        )


def test_connector_document_identity_fields_default_to_none() -> None:
    document = ConnectorDocument(
        reference=_reference(),
        file_name="guide.md",
        revision="1",
    )
    assert document.external_id is None
    assert document.scope is None
    assert document.locator is None
    assert document.renamed_from is None


def test_connector_document_accepts_identity_fields() -> None:
    document = ConnectorDocument(
        reference=_reference(),
        file_name="guide.md",
        revision="1",
        external_id="gdrive:file:abc",
        scope="gdrive:root:folder1",
        locator="guide.md",
        renamed_from="old-guide.md",
    )
    assert document.external_id == "gdrive:file:abc"
    assert document.scope == "gdrive:root:folder1"
    assert document.locator == "guide.md"
    assert document.renamed_from == "old-guide.md"


@pytest.mark.parametrize(
    "field_name",
    ["external_id", "scope", "locator", "renamed_from"],
)
@pytest.mark.parametrize("blank", BLANK)
def test_connector_document_rejects_blank_identity_fields(
    field_name: str, blank: str
) -> None:
    with pytest.raises(DomainValidationError, match=field_name):
        ConnectorDocument(
            reference=_reference(),
            file_name="guide.md",
            revision="1",
            **{field_name: blank},
        )
