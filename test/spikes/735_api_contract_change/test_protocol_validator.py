"""PROTOCOL case minima and hash integrity (no engine accuracy from synthetics)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

SPIKE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "spikes"
    / "735-api-contract-change"
)
CASES_PATH = SPIKE_ROOT / "cases.json"
POC_DIR = SPIKE_ROOT / "poc"

sys.path.insert(0, str(POC_DIR))
from poc_core import (  # noqa: E402
    _PASSWD_LINE,
    classify_oasdiff_result,
)


@pytest.fixture(scope="module")
def cases_payload() -> dict:
    assert CASES_PATH.is_file(), "run scripts/generate_fixtures.py first"
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_at_least_50_content_distinct_pairs(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert len(cases) >= 50
    pairs = {(c["baseline"]["sha256"], c["candidate"]["sha256"]) for c in cases}
    assert len(pairs) >= 50


def test_bucket_and_version_minima(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    buckets = {b: sum(1 for c in cases if c["bucket"] == b) for b in {c["bucket"] for c in cases}}
    assert buckets.get("breaking", 0) >= 15
    assert buckets.get("non_breaking", 0) >= 12
    assert buckets.get("unchanged", 0) >= 5
    assert buckets.get("invalid_or_unsupported", 0) >= 10
    assert buckets.get("incomplete", 0) >= 3
    assert buckets.get("warn_only_completed", 0) >= 5
    assert buckets.get("known_engine_limit", 0) >= 5
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_0") >= 20
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_1") >= 20
    assert sum(1 for c in cases if c.get("multi_change")) >= 5


def test_fixture_hashes_match_protocol(cases_payload: dict) -> None:
    for case in cases_payload["cases"]:
        entries = [case["baseline"], case["candidate"], *case.get("referenced_files", [])]
        for entry in entries:
            path = SPIKE_ROOT / entry["path"]
            assert path.is_file(), path
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == entry["sha256"], (case["id"], entry["path"])


def test_local_ref_cases_hash_shared_schemas(cases_payload: dict) -> None:
    local = [c for c in cases_payload["cases"] if c.get("local_ref")]
    assert len(local) >= 3
    for case in local:
        assert case.get("referenced_files"), case["id"]


def test_validate_module_separates_synthetic_section() -> None:
    text = (
        SPIKE_ROOT / "poc" / "validate_evidence.py"
    ).read_text(encoding="utf-8")
    assert "synthetic_contract_tests" in text
    assert "contributes_to_engine_metrics" in text
    assert "content-distinct" in text or "content_distinct" in text


def test_passwd_pattern_matches_yaml_shortened_form() -> None:
    classic = "root:x:0:0:root:/root:/bin/bash"
    shortened = "cannot construct !!str `root:x:...` into openapi3.Schema"
    assert _PASSWD_LINE.search(classic)
    assert _PASSWD_LINE.search(shortened)


def test_empty_diff_fingerprint_mismatch_is_unconfirmed() -> None:
    mapped = classify_oasdiff_result(
        exit_code=0,
        stdout="[]\n",
        stderr="",
        timed_out=False,
        truncated=False,
        baseline_fingerprint="aaa",
        candidate_fingerprint="bbb",
    )
    assert mapped["classification"] == "unknown"
    assert mapped["reason_code"] == "unconfirmed_change"
    assert mapped["completeness"] == "complete"
    assert mapped["change_status"] == "unknown"
