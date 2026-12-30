"""Dataset integrity seams for #734 shared ShopNova load."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from contracts.dataset import (
    DRIFT_STATUS,
    EXPECTED_OBSERVED_SHA256,
    PRIVATE_DATASET_ENV,
    DatasetIntegrityError,
    dataset_fingerprint,
    load_shopnova_v1,
    require_approved_corpus,
    resolve_dataset_root,
)

DATASET = (
    Path(__file__).resolve().parents[3] / "data" / "eval" / "datasets" / "shopnova" / "v1"
)


def test_load_shopnova_v1_matches_pinned_observed_hash() -> None:
    dataset = load_shopnova_v1(DATASET)
    assert len(dataset.corpus) == 589
    assert dataset.corpus_sha256 == EXPECTED_OBSERVED_SHA256
    assert dataset.integrity_status == DRIFT_STATUS
    assert dataset.is_private is False


def test_require_approved_corpus_fail_closed_while_drift_pending() -> None:
    dataset = load_shopnova_v1(DATASET)
    with pytest.raises(DatasetIntegrityError, match="awaiting_reapproval"):
        require_approved_corpus(dataset)


def test_dataset_meta_excludes_599_gold() -> None:
    meta = json.loads((DATASET / "dataset_meta.json").read_text())
    excludes = set(meta.get("excludes") or [])
    assert "rag_gold_labels.json" in excludes
    assert "test_design_gold_labels.json" in excludes


def test_private_dataset_skips_pinned_sha_and_fingerprints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "private-eval"
    root.mkdir()
    corpus = [
        {
            "source_id": "PRIV-1",
            "source_type": "user_story",
            "title": "private only",
        }
    ]
    corpus_bytes = json.dumps(corpus).encode()
    sha = hashlib.sha256(corpus_bytes).hexdigest()
    (root / "corpus.json").write_bytes(corpus_bytes)
    (root / "dataset_meta.json").write_text(
        json.dumps(
            {
                "corpus_sha256": sha,
                "corpus_timezone": "UTC",
                "integrity_status": "approved",
            }
        )
    )
    monkeypatch.setenv(PRIVATE_DATASET_ENV, str(root))
    resolved, is_private = resolve_dataset_root()
    assert is_private is True
    assert resolved == root.resolve()

    dataset = load_shopnova_v1()
    assert dataset.is_private is True
    assert dataset.corpus_sha256 == sha
    assert dataset.integrity_status == "approved"
    fp = dataset_fingerprint(dataset)
    assert fp.item_count == 1
    assert fp.is_private is True
    assert fp.source_type_counts == {"user_story": 1}
    require_approved_corpus(dataset)
    monkeypatch.delenv(PRIVATE_DATASET_ENV, raising=False)


def test_resolve_dataset_root_default_is_shopnova() -> None:
    prev = os.environ.pop(PRIVATE_DATASET_ENV, None)
    try:
        root, is_private = resolve_dataset_root()
        assert is_private is False
        assert root.name == "v1"
        assert "shopnova" in str(root)
    finally:
        if prev is not None:
            os.environ[PRIVATE_DATASET_ENV] = prev
