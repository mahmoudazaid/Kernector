"""Config E: oasdiff evidence plus Config A ask/citation validation."""

from __future__ import annotations

from typing import Any

import pytest

from application.contracts import AskRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.config_e.runner import ConfigERunnerError, run_config_e_case
from poc.eval_context import EvalRunContext
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash

BASELINE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.0.0"},"paths":{}}'
CANDIDATE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.1.0"},"paths":{}}'


class _FakeAsk:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[Any] = []

    def execute(self, request: Any, settings: Any = None) -> Any:
        self.calls.append((request, settings))

        class _Resp:
            def __init__(self, text: str) -> None:
                self.answer = text
                self.run = {"model": "test-model"}

        return _Resp(self.answer)


def _pins(**overrides: Any) -> dict[str, Any]:
    base = {
        "config": "E",
        "adapter_version": "0.1.0-e",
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
    base.update(overrides)
    return base


def _ctx() -> EvalRunContext:
    return EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-e",
        source_id="SYN-1",
        query="impact?",
        pins=_pins(),
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
    )


def _snapshot() -> dict[str, Any]:
    return {
        "planning_revision_id": "rev-1",
        "content_hash": "h1",
        "evidence_cutoff_at": "2024-01-01T00:00:00Z",
        "revision_at": "2023-01-01T00:00:00Z",
        "snapshot_origin": "historical_revision",
    }


def _citation_ctx(supports: bool = True) -> CitationContext:
    entry = EvidenceIndexEntry(
        artifact_id="art-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="supports WI-1",
        supports_targets=frozenset({"WI-1"} if supports else {"OTHER"}),
        supports_kinds=frozenset({"work_item"}),
    )
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-1"}),
        index={"art-1": entry},
    )


def _ingest_pair():
    ids = iter(("rev-base", "rev-cand"))

    def _fn(**kwargs: Any) -> dict[str, str]:
        return {"revision_id": next(ids)}

    return _fn


def _compare(**kwargs: Any) -> dict[str, Any]:
    return {
        "availability": "available",
        "finding_count": 1,
        "change_ids": ["chg-1"],
        "baseline_revision_id": kwargs["baseline_revision_id"],
        "candidate_revision_id": kwargs["candidate_revision_id"],
    }


def _d_pins() -> dict[str, Any]:
    pins = _pins()
    pins["config"] = "D"
    pins["adapter_version"] = "0.1.0-d"
    pins["model_id"] = "none"
    pins["model_version"] = "none"
    pins["prompt_content_hashes"] = {}
    pins["decoding"] = {}
    pins["retrieval_limit"] = 0
    pins["assemble_token_budget"] = 0
    return pins


def test_config_e_requires_config_d_evidence() -> None:
    with pytest.raises(ConfigERunnerError, match="Config D|oasdiff|evidence"):
        run_config_e_case(
            _ctx(),
            planning_snapshot=_snapshot(),
            contract_id="pets-api",
            baseline_bytes=b"",
            candidate_bytes=CANDIDATE,
            d_pins=_d_pins(),
            ingest_fn=_ingest_pair(),
            compare_fn=_compare,
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            shopnova_content=False,
        )


def test_config_e_confirmed_finding_requires_valid_citations() -> None:
    answer = """
    {
      "impacts": [{"kind": "work_item", "target_id": "WI-1",
                   "evidence_refs": ["art-1"]}],
      "abstained_dimensions": [],
      "unsupported_dimensions": [],
      "no_impact": false,
      "product_gaps": []
    }
    """
    ask = _FakeAsk(answer)
    result = run_config_e_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        contract_id="pets-api",
        baseline_bytes=BASELINE,
        candidate_bytes=CANDIDATE,
        d_pins=_d_pins(),
        ingest_fn=_ingest_pair(),
        compare_fn=_compare,
        assemble_fn=lambda _req: {"bundle": "ok"},
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(supports=True),
        shopnova_content=False,
        evaluation_mode="exploratory",
    )
    assert result.prediction.config == "E"
    assert result.citations_valid is True
    assert result.contract_evidence["finding_count"] == 1
    assert result.acceptance_grade is False
    query = ask.calls[0][0].query
    assert "oasdiff evidence:" in query
    assert "chg-1" in query


def test_config_e_rejects_confirmed_finding_with_invalid_citations() -> None:
    answer = """
    {
      "impacts": [{"kind": "work_item", "target_id": "WI-1",
                   "evidence_refs": ["art-1"]}],
      "abstained_dimensions": [],
      "unsupported_dimensions": [],
      "no_impact": false,
      "product_gaps": []
    }
    """
    with pytest.raises(ConfigERunnerError, match="citation"):
        run_config_e_case(
            _ctx(),
            planning_snapshot=_snapshot(),
            contract_id="pets-api",
            baseline_bytes=BASELINE,
            candidate_bytes=CANDIDATE,
            d_pins=_d_pins(),
            ingest_fn=_ingest_pair(),
            compare_fn=_compare,
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(answer),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(supports=False),
            shopnova_content=False,
        )
