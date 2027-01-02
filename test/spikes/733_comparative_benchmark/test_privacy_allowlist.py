"""Regression tests: private corpus appears only as the five-field allowlist."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

ALLOWLIST = frozenset(
    {
        "is_private",
        "corpus_sha256",
        "item_count",
        "integrity_status",
        "acceptance_status",
    }
)
PRIVATE_META = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "dataset_meta.json"
COMMITTED_META = OUT / "results" / "private_corpus_meta.json"
DENYLIST = (
    "source_type_counts",
    "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT",
    "oie-orange-v1",
    "relationship_type_counts",
    "DatasetFingerprint",
    "data/eval/private/",
    "local_bindings",
    "shopnova/t621",
    "tmp3j9fmdqx",
    "CW20iE10",
    "Customize Application",
    "run_b471581e6c67",
    "audience_counts",
)


def _walk_json(value, path: str = "$"):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from _walk_json(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_json(child, f"{path}[{index}]")


def _private_like(obj: dict) -> bool:
    keys = set(obj)
    return bool(keys & {"source_type_counts", "relationship_type_counts", "ticket_count"}) or (
        "is_private" in keys and "corpus_sha256" in keys
    )


def test_committed_733_json_private_objects_are_allowlisted() -> None:
    for path in OUT.rglob("*.json"):
        rel = str(path.relative_to(OUT))
        if rel.startswith("history/"):
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for loc, obj in _walk_json(payload):
            if isinstance(obj, dict) and _private_like(obj):
                extra = set(obj) - ALLOWLIST
                assert not extra, f"{rel} {loc} has extra private keys {sorted(extra)}"
                missing = ALLOWLIST - set(obj)
                assert not missing, f"{rel} {loc} missing allowlist keys {sorted(missing)}"


def test_committed_733_outputs_do_not_leak_private_metadata() -> None:
    for path in OUT.rglob("*"):
        if not path.is_file():
            continue
        rel = str(path.relative_to(OUT))
        if rel.startswith("history/"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for needle in DENYLIST:
            assert needle not in text, f"{rel} leaked {needle}"
        assert "/Users/" not in text, f"{rel} leaked host path"


def test_generated_private_objects_are_allowlisted(tmp_path: Path) -> None:
    dest = generate_to(tmp_path / "733")
    for path in dest.rglob("*.json"):
        rel = str(path.relative_to(dest))
        payload = json.loads(path.read_text(encoding="utf-8"))
        for loc, obj in _walk_json(payload):
            if isinstance(obj, dict) and _private_like(obj):
                extra = set(obj) - ALLOWLIST
                assert not extra, f"{rel} {loc} has extra private keys {sorted(extra)}"


def test_committed_private_corpus_meta_is_five_fields() -> None:
    payload = json.loads(COMMITTED_META.read_text(encoding="utf-8"))
    assert set(payload) == ALLOWLIST
    assert payload["is_private"] is True
    assert payload["item_count"] == 589
    assert isinstance(payload["corpus_sha256"], str)
    assert len(payload["corpus_sha256"]) == 64


def test_unavailable_does_not_mean_zero_when_local_meta_present() -> None:
    meta_path = PRIVATE_META if PRIVATE_META.is_file() else COMMITTED_META
    if not meta_path.is_file():
        return
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    assert comparison["configurations"]["A"]["precision"] is None
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["precision"] is None
    assert stats["thresholds_relaxed"] is False
