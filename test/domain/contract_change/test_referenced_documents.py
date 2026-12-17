"""ReferencedContractDocument and fingerprint helper (ADR 0021 D2/D6)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    ReferencedContractDocument,
    fingerprint_contract_document,
)
from domain.errors import DomainValidationError
from test.domain.contract_change.conftest import make_document


@pytest.mark.parametrize(
    "path",
    [
        "../secret.json",
        "file:///etc/passwd",
        "https://h/x.json",
        r"..\secret.json",
        r"C:\x.json",
        "./a.json",
        "/abs.json",
        "a//b.json",
        "a/./b.json",
        "a/../b.json",
    ],
)
def test_referenced_document_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(DomainValidationError, match="relative_path"):
        ReferencedContractDocument(relative_path=path, raw_bytes=b"{}")


def test_fingerprint_normalizes_line_endings() -> None:
    lf = fingerprint_contract_document(b'{"a":1}\n')
    crlf = fingerprint_contract_document(b'{"a":1}\r\n')
    assert lf == crlf


def test_fingerprint_avoids_nul_join_collisions() -> None:
    primary = b"primary"
    a = fingerprint_contract_document(
        primary,
        (
            ReferencedContractDocument(relative_path="a", raw_bytes=b"X\0b\0Y"),
        ),
    )
    b = fingerprint_contract_document(
        primary,
        (
            ReferencedContractDocument(relative_path="a", raw_bytes=b"X"),
            ReferencedContractDocument(relative_path="b", raw_bytes=b"Y"),
        ),
    )
    assert a != b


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


def test_fingerprint_accepts_non_utf8_bytes() -> None:
    """Non-UTF-8 uploads must fingerprint, not raise (D5 → unknown)."""
    latin1 = "café".encode("latin-1")
    digest = fingerprint_contract_document(latin1)
    utf8 = fingerprint_contract_document("café".encode("utf-8"))
    assert digest != utf8
    assert fingerprint_contract_document(latin1) == digest
    # File-level digest uses the raw: prefix inside the composite JSON.
    from domain.contract_change.models import _fingerprint_file_bytes

    assert _fingerprint_file_bytes(latin1).startswith("raw:")
