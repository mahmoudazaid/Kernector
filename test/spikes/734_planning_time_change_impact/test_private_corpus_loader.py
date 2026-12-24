"""Private exploratory corpus loading requires explicit owner authorization."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from contracts.dataset import DatasetIntegrityError
from contracts.private_corpus import (
    PRIVATE_ALLOWLIST,
    load_private_corpus_for_exploratory,
    sanitized_private_metadata,
)


def _write_private_tree(root: Path) -> None:
    corpus = [{"source_id": "P-1", "source_type": "user_story", "title": "x"}]
    corpus_bytes = (json.dumps(corpus) + "\n").encode("utf-8")
    (root / "corpus.json").write_bytes(corpus_bytes)
    sha = hashlib.sha256(corpus_bytes).hexdigest()
    (root / "dataset_meta.json").write_text(
        json.dumps(
            {
                "dataset_id": "private-fixture",
                "corpus_sha256": sha,
                "approved_corpus_sha256": "",
                "integrity_status": "corpus_hash_drift_awaiting_reapproval",
                "corpus_timezone": "UTC",
                "source_type_counts": {"user_story": 1},
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _private_root(tmp_path: Path) -> Path:
    root = tmp_path / "eval" / "private" / "fixture"
    root.mkdir(parents=True)
    _write_private_tree(root)
    return root


def test_private_exploratory_load_requires_owner_authorization(tmp_path: Path) -> None:
    root = _private_root(tmp_path)
    with pytest.raises(DatasetIntegrityError, match="authorization"):
        load_private_corpus_for_exploratory(root, owner_authorized=False)


def test_sanitized_private_metadata_is_allowlisted_only(tmp_path: Path) -> None:
    root = _private_root(tmp_path)
    loaded = load_private_corpus_for_exploratory(root, owner_authorized=True)
    public = sanitized_private_metadata(loaded)
    assert set(public) == set(PRIVATE_ALLOWLIST)
    dumped = json.dumps(public)
    assert "source_type_counts" not in dumped
    assert str(root) not in dumped
    assert "private-fixture" not in dumped
