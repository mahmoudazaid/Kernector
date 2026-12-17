"""Ports for API contract normalization and comparison (ADR 0021)."""

from __future__ import annotations

from typing import Protocol

from domain.contract_change.models import (
    ContractChangeEvidence,
    ContractDocumentInput,
    NormalizationFailure,
    NormalizationSuccess,
    NormalizedContractSpec,
)


class SpecificationNormalizer(Protocol):
    """Normalize a raw contract document to OpenAPI 3.x or refuse.

    Fakeable without converters or oasdiff. #735 does not ship a converter;
    Swagger 2.0 must yield ``NormalizationFailure(conversion_required)``.

    Relative-file companions travel on
    ``ContractDocumentInput.referenced_documents`` so #736 can bundle them
    without inventing a second port argument.
    """

    def normalize(
        self, document: ContractDocumentInput
    ) -> NormalizationSuccess | NormalizationFailure:
        """Return lossless success or a typed failure."""
        ...


class ContractChangeSource(Protocol):
    """Compare two lossless normalized specs; return evidence only.

    Direction is always baseline → candidate. Callers must pass specs from
    ``NormalizationSuccess`` only. No oasdiff types may appear here.
    """

    def compare(
        self,
        *,
        baseline: NormalizedContractSpec,
        candidate: NormalizedContractSpec,
    ) -> ContractChangeEvidence:
        """Compare *baseline* to *candidate* and return evidence."""
        ...
