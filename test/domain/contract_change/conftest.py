"""Synthetic fixtures for contract_change domain tests (not PoC engine)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    ContractDocumentInput,
    ContractDocumentProvenance,
    NormalizationFidelity,
    NormalizedContractSpec,
    ReferencedContractDocument,
    fingerprint_contract_document,
)


def make_document(
    raw: bytes = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}',
    *,
    declared_format: str = "openapi_3_0",
    referenced_documents: tuple[ReferencedContractDocument, ...] = (),
) -> ContractDocumentInput:
    return ContractDocumentInput(
        raw_bytes=raw,
        media_hint="json",
        declared_format=declared_format,  # type: ignore[arg-type]
        content_fingerprint=fingerprint_contract_document(raw, referenced_documents),
        provenance=ContractDocumentProvenance(source_kind="synthetic_fixture"),
        referenced_documents=referenced_documents,
    )


def make_spec(
    document: ContractDocumentInput | None = None,
    *,
    fidelity: NormalizationFidelity = NormalizationFidelity.EXACT,
    normalized_format: str = "openapi_3_0",
) -> NormalizedContractSpec:
    doc = document or make_document()
    return NormalizedContractSpec(
        normalized_bytes=doc.raw_bytes,
        normalized_format=normalized_format,  # type: ignore[arg-type]
        openapi_version="3.0.3" if normalized_format == "openapi_3_0" else "3.1.0",
        fidelity=fidelity,
        warnings=(),
        original=doc,
        normalized_fingerprint=doc.content_fingerprint,
    )


@pytest.fixture
def sample_document() -> ContractDocumentInput:
    return make_document()


@pytest.fixture
def sample_spec(sample_document: ContractDocumentInput) -> NormalizedContractSpec:
    return make_spec(sample_document)
