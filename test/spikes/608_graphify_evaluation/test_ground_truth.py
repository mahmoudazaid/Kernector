"""Ground-truth curation rejects unreviewed all-PR-file dumps as frozen."""

from __future__ import annotations

import pytest

from spike608_contracts.ground_truth import GroundTruthError, all_gt_paths, validate_ground_truth


def test_dual_reviewed_requires_distinct_reviewers() -> None:
    with pytest.raises(GroundTruthError, match="distinct reviewers"):
        validate_ground_truth(
            {
                "case_id": "c1",
                "status": "dual_reviewed",
                "reviewer_a": "alice",
                "reviewer_b": "alice",
                "affected_files": ["a.py"],
                "affected_tests": [],
                "excluded_paths": [
                    {"path": "README.md", "reason": "docs_only"},
                ],
            }
        )


def test_frozen_rejects_all_pr_files_curation_method() -> None:
    with pytest.raises(GroundTruthError, match="all_pr_files"):
        validate_ground_truth(
            {
                "case_id": "c1",
                "status": "frozen",
                "reviewer_a": "alice",
                "reviewer_b": "bob",
                "affected_files": ["a.py"],
                "affected_tests": ["tests/test_a.py"],
                "excluded_paths": [],
                "curation_method": "all_pr_files",
            }
        )


def test_all_gt_paths_unions_files_and_tests() -> None:
    record = validate_ground_truth(
        {
            "case_id": "c1",
            "status": "frozen",
            "reviewer_a": "alice",
            "reviewer_b": "bob",
            "affected_files": ["a.py"],
            "affected_tests": ["tests/test_a.py"],
            "excluded_paths": [
                {"path": "fmt.py", "reason": "formatting_only"},
            ],
            "disagreements": [],
            "curation_method": "independent_review",
        }
    )
    assert all_gt_paths(record) == ("a.py", "tests/test_a.py")
