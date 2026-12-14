"""ShopNova shared dataset load + integrity checks for #734 consumers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

EXPECTED_OBSERVED_SHA256 = (
    "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
)
DRIFT_STATUS = "corpus_hash_drift_awaiting_reapproval"


@dataclass(frozen=True)
class ShopNovaDataset:
    """Loaded shared ShopNova v1 dataset with integrity metadata."""

    root: Path
    corpus: list[dict]
    corpus_sha256: str
    integrity_status: str
    meta: dict


class DatasetIntegrityError(ValueError):
    """Raised when dataset files fail integrity or schema expectations."""


def corpus_sha256(corpus_path: Path) -> str:
    """Return SHA-256 hex digest of corpus bytes."""
    return hashlib.sha256(corpus_path.read_bytes()).hexdigest()


def load_shopnova_v1(root: Path | None = None) -> ShopNovaDataset:
    """Load and validate the shared ShopNova v1 dataset.

    Does not clear hash-drift status. Callers that require an owner-approved
    corpus must check ``integrity_status`` explicitly.
    """
    base = root or Path("data/eval/datasets/shopnova/v1")
    corpus_path = base / "corpus.json"
    meta_path = base / "dataset_meta.json"
    if not corpus_path.is_file():
        raise DatasetIntegrityError(f"missing corpus: {corpus_path}")
    if not meta_path.is_file():
        raise DatasetIntegrityError(f"missing dataset_meta: {meta_path}")

    corpus = json.loads(corpus_path.read_text())
    if not isinstance(corpus, list) or not corpus:
        raise DatasetIntegrityError("corpus.json must be a non-empty list")

    sha = corpus_sha256(corpus_path)
    meta = json.loads(meta_path.read_text())
    status = str(meta.get("integrity_status") or "")
    if sha != meta.get("corpus_sha256"):
        raise DatasetIntegrityError(
            "corpus SHA-256 does not match dataset_meta.corpus_sha256"
        )
    if sha != EXPECTED_OBSERVED_SHA256:
        raise DatasetIntegrityError(
            f"unexpected corpus SHA-256: {sha} (pin observed {EXPECTED_OBSERVED_SHA256})"
        )
    corpus_timezone = meta.get("corpus_timezone")
    if not isinstance(corpus_timezone, str) or not corpus_timezone.strip():
        raise DatasetIntegrityError(
            "dataset_meta.corpus_timezone is required to interpret naive timestamps"
        )

    for item in corpus:
        if not isinstance(item, dict):
            raise DatasetIntegrityError("corpus items must be objects")
        if not item.get("source_id") or not item.get("source_type"):
            raise DatasetIntegrityError(
                "corpus items require source_id and source_type"
            )

    return ShopNovaDataset(
        root=base,
        corpus=corpus,
        corpus_sha256=sha,
        integrity_status=status,
        meta=meta,
    )


def require_approved_corpus(dataset: ShopNovaDataset) -> None:
    """Fail closed unless owner reapproval cleared hash drift."""
    if dataset.integrity_status == DRIFT_STATUS:
        raise DatasetIntegrityError(
            "corpus_hash_drift_awaiting_reapproval: owner reapproval required"
        )
    if dataset.integrity_status != "approved":
        raise DatasetIntegrityError(
            f"corpus not approved (status={dataset.integrity_status!r})"
        )
