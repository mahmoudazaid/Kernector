"""Acceptance snapshots must be historical revisions, not current-content hashes."""

from __future__ import annotations

from typing import Any

import pytest

from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from contracts.eligibility import planning_snapshot_reconstructable
from contracts.snapshot_policy import SnapshotPolicyError, require_mode_snapshot
from poc.eval_context import EvalRunContext
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash
from poc.runner import ConfigARunnerError, run_config_a_case


def _pins() -> dict[str, Any]:
    return {
        "config": "A",
        "adapter_version": "0.1.0",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "test-model",
        "model_version": "1",
        "prompt_content_hashes": {IMPACT_PROMPT_KEY: impact_prompt_content_hash()},
        "decoding": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 512},
        "retrieval_limit": 8,
        "assemble_token_budget": 4000,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }


def _snapshot(**overrides: Any) -> dict[str, Any]:
    base = {
        "planning_revision_id": "rev-1",
        "content_hash": "h1",
        "evidence_cutoff_at": "2024-01-01T00:00:00Z",
        "revision_at": "2023-01-01T00:00:00Z",
        "snapshot_origin": "historical_revision",
    }
    base.update(overrides)
    return base


def _ctx() -> EvalRunContext:
    return EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-1",
        source_id="SYN-1",
        query="impact?",
        pins=_pins(),
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
    )


def _citation_ctx() -> CitationContext:
    entry = EvidenceIndexEntry(
        artifact_id="art-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="supports WI-1",
        supports_targets=frozenset({"WI-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-1"}),
        index={"art-1": entry},
    )


def test_current_content_snapshot_is_structurally_reconstructable() -> None:
    current = _snapshot(
        snapshot_origin="current_content",
        planning_revision_id="rev-SYN-1-deadbeef",
    )
    assert planning_snapshot_reconstructable(current) is True


def test_acceptance_mode_rejects_current_content_snapshot() -> None:
    current = _snapshot(
        snapshot_origin="current_content",
        planning_revision_id="rev-SYN-1-deadbeef",
    )
    with pytest.raises(SnapshotPolicyError, match="historical"):
        require_mode_snapshot(current, evaluation_mode="acceptance")


def test_acceptance_mode_accepts_historical_revision_snapshot() -> None:
    require_mode_snapshot(_snapshot(), evaluation_mode="acceptance")


def test_exploratory_mode_allows_tagged_current_content_snapshot() -> None:
    tagged = require_mode_snapshot(
        _snapshot(
            snapshot_origin="current_content",
            planning_revision_id="rev-SYN-1-deadbeef",
        ),
        evaluation_mode="exploratory",
    )
    assert tagged["snapshot_origin"] == "current_content"
    assert tagged["acceptance_grade"] is False


def test_config_a_acceptance_run_rejects_current_content_snapshot() -> None:
    with pytest.raises(ConfigARunnerError, match="historical|acceptance"):
        run_config_a_case(
            _ctx(),
            planning_snapshot=_snapshot(
                snapshot_origin="current_content",
                planning_revision_id="rev-SYN-1-deadbeef",
            ),
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=object(),
            ask_request_factory=object(),
            citation_context=_citation_ctx(),
            shopnova_content=False,
            evaluation_mode="acceptance",
        )
