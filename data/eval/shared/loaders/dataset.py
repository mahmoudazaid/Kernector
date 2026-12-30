"""ShopNova shared dataset load + integrity checks for #734 consumers.

Authorized private datasets may live outside the git tree. Configure via
``KERNECTOR_EVAL_PRIVATE_DATASET_ROOT`` or an explicit ``root`` argument.
Private roots must never be committed; only sanitized fingerprints/reports
leave the machine, and only when the operator authorizes transmission.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

EXPECTED_OBSERVED_SHA256 = (
    "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
)
DRIFT_STATUS = "corpus_hash_drift_awaiting_reapproval"
PRIVATE_DATASET_ENV = "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT"


@dataclass(frozen=True)
class ShopNovaDataset:
    """Loaded shared ShopNova v1 dataset with integrity metadata."""

    root: Path
    corpus: list[dict]
    corpus_sha256: str
    integrity_status: str
    meta: dict
    is_private: bool = False


@dataclass(frozen=True)
class DatasetFingerprint:
    """Reproducible, non-sensitive fingerprint for local/private datasets."""

    root: str
    corpus_sha256: str
    item_count: int
    source_type_counts: dict[str, int]
    is_private: bool
    integrity_status: str


class DatasetIntegrityError(ValueError):
    """Raised when dataset files fail integrity or schema expectations."""


def corpus_sha256(corpus_path: Path) -> str:
    """Return SHA-256 hex digest of corpus bytes."""
    return hashlib.sha256(corpus_path.read_bytes()).hexdigest()


def _path_looks_private(resolved: Path) -> bool:
    """True for env-configured or gitignored private eval roots."""
    env_raw = os.environ.get(PRIVATE_DATASET_ENV, "").strip()
    if env_raw and resolved == Path(env_raw).expanduser().resolve():
        return True
    parts = {p.lower() for p in resolved.parts}
    if "private" in parts and ("eval" in parts or "kernector-private-datasets" in parts):
        return True
    return resolved.name.startswith(".kernector-private")


def resolve_dataset_root(root: Path | None = None) -> tuple[Path, bool]:
    """Resolve dataset root and whether it is an authorized private path.

    Priority: explicit ``root`` → ``KERNECTOR_EVAL_PRIVATE_DATASET_ROOT`` →
    in-repo ShopNova v1. Private paths are confidential local data (load does
    not transmit; only sanitized fingerprints belong in committed reports).
    """
    if root is not None:
        resolved = Path(root).expanduser().resolve()
        return resolved, _path_looks_private(resolved)

    env_raw = os.environ.get(PRIVATE_DATASET_ENV, "").strip()
    if env_raw:
        return Path(env_raw).expanduser().resolve(), True
    return Path("data/eval/datasets/shopnova/v1").resolve(), False


def dataset_fingerprint(dataset: ShopNovaDataset) -> DatasetFingerprint:
    """Build a sanitized aggregate fingerprint (safe for sanitized reports)."""
    counts: dict[str, int] = {}
    for item in dataset.corpus:
        key = str(item.get("source_type") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return DatasetFingerprint(
        root=str(dataset.root),
        corpus_sha256=dataset.corpus_sha256,
        item_count=len(dataset.corpus),
        source_type_counts=dict(sorted(counts.items())),
        is_private=dataset.is_private,
        integrity_status=dataset.integrity_status,
    )


def load_shopnova_v1(root: Path | None = None) -> ShopNovaDataset:
    """Load and validate the shared ShopNova v1 dataset (or private substitute).

    Does not clear hash-drift status. Callers that require an owner-approved
    corpus must check ``integrity_status`` explicitly.

    Private datasets (via env) skip the pinned in-repo SHA expectation but still
    require corpus/meta self-consistency and ``approved`` before evaluation use.
    """
    base, is_private = resolve_dataset_root(root)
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
    if not is_private and sha != EXPECTED_OBSERVED_SHA256:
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
        is_private=is_private,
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
