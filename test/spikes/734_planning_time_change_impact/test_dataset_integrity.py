"""Dataset integrity seams for #734 shared ShopNova load."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.dataset import (
    DRIFT_STATUS,
    EXPECTED_OBSERVED_SHA256,
    DatasetIntegrityError,
    load_shopnova_v1,
    require_approved_corpus,
)

DATASET = (
    Path(__file__).resolve().parents[3] / "data" / "eval" / "datasets" / "shopnova" / "v1"
)


def test_load_shopnova_v1_matches_pinned_observed_hash() -> None:
    dataset = load_shopnova_v1(DATASET)
    assert len(dataset.corpus) == 589
    assert dataset.corpus_sha256 == EXPECTED_OBSERVED_SHA256
    assert dataset.integrity_status == DRIFT_STATUS


def test_require_approved_corpus_fail_closed_while_drift_pending() -> None:
    dataset = load_shopnova_v1(DATASET)
    with pytest.raises(DatasetIntegrityError, match="awaiting_reapproval"):
        require_approved_corpus(dataset)


def test_dataset_meta_excludes_599_gold() -> None:
    meta = json.loads((DATASET / "dataset_meta.json").read_text())
    excludes = set(meta.get("excludes") or [])
    assert "rag_gold_labels.json" in excludes
    assert "test_design_gold_labels.json" in excludes
