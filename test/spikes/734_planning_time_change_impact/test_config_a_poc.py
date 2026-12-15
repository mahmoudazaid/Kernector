"""Config A poc: AskKnowledge reasoning + filters + auth gates (synthetic)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.eval_context import EvalRunContext
from poc.relationship_filters import (
    UnsupportedRelationshipFilterError,
    validate_relationship_filters,
)
from poc.runner import ConfigARunnerError, run_config_a_case


@dataclass
class _AskRequest:
    query: str
    prompt_key: str | None = None


@dataclass
class _AskResponse:
    answer: str


class _FakeAsk:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[Any] = []

    def execute(self, request: Any, settings: Any = None) -> _AskResponse:
        self.calls.append(request)
        return _AskResponse(answer=self.answer)


def _pins() -> dict[str, Any]:
    return {
        "config": "A",
        "adapter_version": "0.1.0",
        "prompt_content_hashes": {"impact_identification": "a" * 64},
    }


def _ctx(**overrides) -> EvalRunContext:
    base = dict(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-1",
        source_id="SYN-1",
        query="impact?",
        pins=_pins(),
        index_root="/tmp/index",
        shopnova_eval_authorized=False,
    )
    base.update(overrides)
    return EvalRunContext(**base)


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


def test_unsupported_relationship_filter_rejected() -> None:
    with pytest.raises(UnsupportedRelationshipFilterError):
        validate_relationship_filters({"not_a_real_filter": "true"})


def test_runner_uses_ask_and_validates_citations() -> None:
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
    result = run_config_a_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda **kwargs: {"bundle": "ok"},
        list_relationships_fn=lambda **kwargs: [{"edge": "e1"}],
        ask=ask,
        ask_request_factory=lambda **kwargs: _AskRequest(**kwargs),
        citation_context=_citation_ctx(supports=True),
    )
    assert result.citations_valid is True
    assert ask.calls
    assert result.prediction["impacts"][0]["target_id"] == "WI-1"


def test_runner_rejects_irrelevant_citation() -> None:
    answer = """
    {"impacts": [{"kind": "work_item", "target_id": "WI-1",
                  "evidence_refs": ["art-1"]}],
     "abstained_dimensions": [], "unsupported_dimensions": [],
     "no_impact": false, "product_gaps": []}
    """
    result = run_config_a_case(
        _ctx(),
        planning_snapshot={"planning_revision_id": "rev-1"},
        assemble_fn=lambda **kwargs: {},
        list_relationships_fn=lambda **kwargs: [],
        ask=_FakeAsk(answer),
        ask_request_factory=lambda **kwargs: _AskRequest(**kwargs),
        citation_context=_citation_ctx(supports=False),
    )
    assert result.citations_valid is False
    assert result.citation_error is not None


def test_shopnova_content_requires_eval_authorization() -> None:
    with pytest.raises(ConfigARunnerError, match="not authorized"):
        run_config_a_case(
            _ctx(shopnova_eval_authorized=False),
            planning_snapshot={"planning_revision_id": "rev-1"},
            assemble_fn=lambda **kwargs: {},
            list_relationships_fn=lambda **kwargs: [],
            ask=_FakeAsk('{"impacts": [], "abstained_dimensions": [], '
                         '"unsupported_dimensions": [], "no_impact": true, '
                         '"product_gaps": []}'),
            ask_request_factory=lambda **kwargs: _AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            shopnova_content=True,
        )


def test_missing_revision_rejected() -> None:
    with pytest.raises(ConfigARunnerError, match="reconstructable"):
        run_config_a_case(
            _ctx(),
            planning_snapshot={},
            assemble_fn=lambda **kwargs: {},
            list_relationships_fn=lambda **kwargs: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: _AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )
