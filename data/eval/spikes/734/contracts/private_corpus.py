"""Authorized private-corpus loading for exploratory evaluation.

Committed outputs may only carry the five-field private allowlist. Source-type
counts, dataset ids, and private filesystem paths stay local.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contracts.dataset import (
    DatasetIntegrityError,
    ShopNovaDataset,
    load_shopnova_v1,
)

PRIVATE_ALLOWLIST = (
    "is_private",
    "corpus_sha256",
    "item_count",
    "integrity_status",
    "acceptance_status",
)


def load_private_corpus_for_exploratory(
    root: Path,
    *,
    owner_authorized: bool,
) -> ShopNovaDataset:
    """
    Load a private corpus for exploratory evaluation.

    Args:
        root (Path): Local private dataset root.
        owner_authorized (bool): Explicit owner authorization flag.

    Returns:
        ShopNovaDataset: Loaded private corpus.

    Raises:
        DatasetIntegrityError: Authorization missing or corpus invalid.
    """
    if not owner_authorized:
        raise DatasetIntegrityError(
            "private corpus requires explicit owner authorization"
        )
    dataset = load_shopnova_v1(root)
    if not dataset.is_private:
        raise DatasetIntegrityError("root is not a private evaluation corpus")
    return dataset


def sanitized_private_metadata(
    dataset: ShopNovaDataset,
    *,
    acceptance_status: str = "INCONCLUSIVE",
) -> dict[str, Any]:
    """
    Return the committed private-metadata allowlist.

    Args:
        dataset (ShopNovaDataset): Loaded private corpus.
        acceptance_status (str): Public acceptance status label.

    Returns:
        dict[str, Any]: Exactly the five allowlisted private fields.
    """
    return {
        "is_private": True,
        "corpus_sha256": dataset.corpus_sha256,
        "item_count": len(dataset.corpus),
        "integrity_status": dataset.integrity_status,
        "acceptance_status": acceptance_status,
    }
