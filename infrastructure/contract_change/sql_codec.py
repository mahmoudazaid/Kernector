"""JSON codecs for revision provenance and evidence text tuples."""

from __future__ import annotations

import base64
import json
from datetime import datetime

from domain.contract_change.models import (
    ContractDocumentProvenance,
    ReferencedContractDocument,
)
from domain.knowledge import SourceReference


def dumps_refs(refs: tuple[ReferencedContractDocument, ...]) -> str:
    payload = [
        {
            "relative_path": ref.relative_path,
            "raw_bytes_b64": base64.b64encode(ref.raw_bytes).decode("ascii"),
        }
        for ref in refs
    ]
    return json.dumps(payload, separators=(",", ":"))


def loads_refs(raw: str) -> tuple[ReferencedContractDocument, ...]:
    payload = json.loads(raw)
    return tuple(
        ReferencedContractDocument(
            relative_path=item["relative_path"],
            raw_bytes=base64.b64decode(item["raw_bytes_b64"]),
        )
        for item in payload
    )


def dumps_provenance(provenance: ContractDocumentProvenance) -> str:
    reference = provenance.source_reference
    payload = {
        "source_kind": provenance.source_kind,
        "locator": provenance.locator,
        "captured_at": (
            provenance.captured_at.isoformat() if provenance.captured_at else None
        ),
        "source_reference": (
            None
            if reference is None
            else {
                "source_id": reference.source_id,
                "source_type": reference.source_type,
            }
        ),
    }
    return json.dumps(payload, separators=(",", ":"))


def loads_provenance(raw: str) -> ContractDocumentProvenance:
    payload = json.loads(raw)
    captured = payload.get("captured_at")
    reference = payload.get("source_reference")
    return ContractDocumentProvenance(
        source_kind=payload["source_kind"],
        locator=payload.get("locator"),
        captured_at=datetime.fromisoformat(captured) if captured else None,
        source_reference=(
            None
            if not reference
            else SourceReference(
                source_id=reference["source_id"],
                source_type=reference["source_type"],
            )
        ),
    )


def dumps_strings(values: tuple[str, ...]) -> str:
    return json.dumps(list(values), separators=(",", ":"))


def loads_strings(raw: str) -> tuple[str, ...]:
    payload = json.loads(raw)
    return tuple(str(item) for item in payload)
