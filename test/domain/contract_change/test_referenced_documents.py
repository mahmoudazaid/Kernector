"""ReferencedContractDocument and fingerprint helper (ADR 0021 D2/D6)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    ReferencedContractDocument,
    fingerprint_contract_document,
)
from domain.errors import DomainValidationError
from test.domain.contract_change.conftest import make_document


def test_referenced_document_rejects_parent_segments() -> None:
    with pytest.raises(DomainValidationError, match="relative_path"):
        ReferencedContractDocument(relative_path="../secret.json", raw_bytes=b"{}")


def test_document_input_accepts_referenced_companions() -> None:
    ref = ReferencedContractDocument(
        relative_path="shared/schema.json",
        raw_bytes=b'{"type":"object"}',
    )
    document = make_document(referenced_documents=(ref,))
    assert document.referenced_documents[0].relative_path == "shared/schema.json"


def test_document_input_rejects_duplicate_ref_paths() -> None:
    ref_a = ReferencedContractDocument(relative_path="a.json", raw_bytes=b"1")
    ref_b = ReferencedContractDocument(relative_path="a.json", raw_bytes=b"2")
    with pytest.raises(DomainValidationError, match="duplicate"):
        make_document(referenced_documents=(ref_a, ref_b))


def test_fingerprint_includes_referenced_bytes() -> None:
    primary = b'{"openapi":"3.0.3"}'
    alone = fingerprint_contract_document(primary)
    with_ref = fingerprint_contract_document(
        primary,
        (
            ReferencedContractDocument(
                relative_path="shared.json",
                raw_bytes=b'{"type":"string"}',
            ),
        ),
    )
    assert alone != with_ref
