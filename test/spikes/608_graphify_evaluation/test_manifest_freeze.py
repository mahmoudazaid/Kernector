"""Seam 7: evaluation refuses to score unless manifest/GT frozen."""

from __future__ import annotations

import pytest

from spike608_contracts.manifest import (
    ManifestError,
    assert_can_score,
    validate_manifest,
)


def _case(i: int, pair: str = "pair_a") -> dict:
    return {
        "case_id": f"{pair}-{i:02d}",
        "pair_id": pair,
        "producer_repo": "org/producer",
        "consumer_repo": "org/consumer",
        "pr_number": 1000 + i,
        "pr_url": f"https://github.com/org/consumer/pull/{1000 + i}",
        "eligibility": "eligible",
        "planning_input_reconstructable": True,
    }


def test_frozen_manifest_requires_exactly_20_eligible_across_two_pairs() -> None:
    cases = [_case(i, "pair_a") for i in range(1, 11)] + [
        _case(i, "pair_b") for i in range(1, 11)
    ]
    raw = {
        "status": "frozen",
        "pairs": [{"pair_id": "pair_a"}, {"pair_id": "pair_b"}],
        "cases": cases,
        "sampling_window": {"sort": "merged_at_asc"},
        "exclusions": [],
    }
    manifest = validate_manifest(raw)
    assert len(manifest.eligible_cases) == 20
    assert_can_score(manifest=manifest, gt_frozen=True)


def test_cannot_score_draft_manifest() -> None:
    raw = {
        "status": "draft",
        "pairs": [{"pair_id": "pair_a"}, {"pair_id": "pair_b"}],
        "cases": [_case(1, "pair_a"), _case(1, "pair_b")],
        "sampling_window": {},
        "exclusions": [],
    }
    manifest = validate_manifest(raw)
    with pytest.raises(ManifestError, match="not frozen"):
        assert_can_score(manifest=manifest, gt_frozen=True)


def test_eligible_requires_reconstructable_planning_input() -> None:
    bad = _case(1)
    bad["planning_input_reconstructable"] = False
    with pytest.raises(ManifestError, match="reconstructable"):
        validate_manifest(
            {
                "status": "draft",
                "pairs": [{"pair_id": "pair_a"}, {"pair_id": "pair_b"}],
                "cases": [bad],
                "sampling_window": {},
                "exclusions": [],
            }
        )
