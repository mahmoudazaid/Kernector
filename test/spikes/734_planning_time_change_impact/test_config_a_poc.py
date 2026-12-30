"""Config A poc: AskKnowledge reasoning + filters + auth gates (synthetic)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from application.contracts import AskRequest
from application.project.assemble_context import AssembleProjectContextRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from contracts.freeze import FreezeContractError
from poc.eval_context import EvalRunContext
from poc.impact_reasoner import build_impact_query, parse_impact_answer
from poc.prompts import (
    IMPACT_PROMPT_KEY,
    Spike734PromptRepository,
    build_spike734_prompt_repository,
    impact_prompt_content_hash,
)
from poc.relationship_filters import (
    UnsupportedRelationshipFilterError,
    validate_relationship_filters,
)
from poc.runner import ConfigARunnerError, run_config_a_case


@dataclass
class _AskResponse:
    answer: str
    run: Any = None


class _FakeAsk:
    def __init__(self, answer: str, *, outcome: str = "success") -> None:
        self.answer = answer
        self.outcome = outcome
        self.calls: list[tuple[Any, Any]] = []

    def execute(self, request: Any, settings: Any = None) -> _AskResponse:
        self.calls.append((request, settings))

        @dataclass
        class _Run:
            outcome: str

        return _AskResponse(answer=self.answer, run=_Run(outcome=self.outcome))


def _full_pins(**overrides) -> dict[str, Any]:
    base = {
        "config": "A",
        "adapter_version": "0.1.0",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "test-model",
        "model_version": "1",
        "prompt_content_hashes": {
            IMPACT_PROMPT_KEY: impact_prompt_content_hash()
        },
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


def _snapshot(**overrides) -> dict[str, Any]:
    base = {
        "planning_revision_id": "rev-1",
        "content_hash": "h1",
        "evidence_cutoff_at": "2024-01-01T00:00:00Z",
        "revision_at": "2023-01-01T00:00:00Z",
    }
    base.update(overrides)
    return base


def _ctx(**overrides) -> EvalRunContext:
    base = dict(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-1",
        source_id="SYN-1",
        query="impact?",
        pins=_full_pins(),
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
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


def test_prompt_repository_exposes_impact_key() -> None:
    repo = build_spike734_prompt_repository()
    assert isinstance(repo, Spike734PromptRepository)
    assert IMPACT_PROMPT_KEY in repo.all()
    assert repo.default_key() == IMPACT_PROMPT_KEY


def test_runner_uses_product_assemble_and_ask_request() -> None:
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
    assemble_calls: list[AssembleProjectContextRequest] = []
    list_calls: list[tuple] = []

    def assemble_fn(request: AssembleProjectContextRequest) -> dict:
        assemble_calls.append(request)
        return {"bundle": "ok"}

    def list_fn(project_id: str, key: str, filters=None) -> list:
        list_calls.append((project_id, key, filters))
        return [{"edge": "e1"}, {"edge": "e2"}]

    result = run_config_a_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        assemble_fn=assemble_fn,
        list_relationships_fn=list_fn,
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(supports=True),
    )
    assert result.citations_valid is True
    assert result.prediction["citations_valid"] is True
    assert result.prediction["impacts"][0]["target_id"] == "WI-1"
    assert assemble_calls
    assert assemble_calls[0].project_id == "proj"
    assert assemble_calls[0].token_budget == 4000
    assert assemble_calls[0].query == "impact?"
    assert list_calls == [("proj", "SYN-1", {"verified_current": "true"})]
    request, settings = ask.calls[0]
    assert isinstance(request, AskRequest)
    assert request.prompt_key == IMPACT_PROMPT_KEY
    assert request.retrieval_limit == 8
    assert settings == {"temperature": 0.0, "top_p": 1.0, "max_tokens": 512}
    assert result.ask_run is not None
    assert result.ask_run["outcome"] == "success"


def test_runner_rejects_irrelevant_citation() -> None:
    answer = """
    {"impacts": [{"kind": "work_item", "target_id": "WI-1",
                  "evidence_refs": ["art-1"]}],
     "abstained_dimensions": [], "unsupported_dimensions": [],
     "no_impact": false, "product_gaps": []}
    """
    result = run_config_a_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        assemble_fn=lambda request: {},
        list_relationships_fn=lambda project_id, key, filters=None: [],
        ask=_FakeAsk(answer),
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(supports=False),
    )
    assert result.citations_valid is False
    assert result.citation_error is not None
    assert result.prediction["citations_valid"] is False


def test_shopnova_content_requires_eval_authorization() -> None:
    with pytest.raises(ConfigARunnerError, match="not authorized"):
        run_config_a_case(
            _ctx(shopnova_eval_authorized=False),
            planning_snapshot=_snapshot(),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk(
                '{"impacts": [], "abstained_dimensions": [], '
                '"unsupported_dimensions": [], "no_impact": true, '
                '"product_gaps": []}'
            ),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            shopnova_content=True,
        )


def test_missing_revision_rejected() -> None:
    with pytest.raises(ConfigARunnerError, match="reconstructable"):
        run_config_a_case(
            _ctx(),
            planning_snapshot={},
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )


def test_gt_keys_in_snapshot_rejected() -> None:
    with pytest.raises(ConfigARunnerError, match="GT fields"):
        run_config_a_case(
            _ctx(),
            planning_snapshot=_snapshot(ground_truth={"impacts": []}),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )


def test_citation_context_scope_must_match_ctx() -> None:
    bad = CitationContext(
        workspace_id="other-ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset(),
        index={},
    )
    with pytest.raises(ConfigARunnerError, match="workspace_id"):
        run_config_a_case(
            _ctx(),
            planning_snapshot=_snapshot(),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=bad,
        )


def test_incomplete_pins_rejected() -> None:
    with pytest.raises(FreezeContractError):
        run_config_a_case(
            _ctx(pins={"config": "A"}),
            planning_snapshot=_snapshot(),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )


def test_insufficient_knowledge_abstains_all_dimensions() -> None:
    from application.grounded_rag_policy import INSUFFICIENT_KNOWLEDGE_ANSWER

    ask = _FakeAsk(INSUFFICIENT_KNOWLEDGE_ANSWER, outcome="insufficient")
    result = run_config_a_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        assemble_fn=lambda request: {},
        list_relationships_fn=lambda project_id, key, filters=None: [],
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
    )
    assert set(result.prediction["abstained_dimensions"]) == {
        "work_items",
        "requirements",
        "tests",
        "conflicts",
    }
    assert "insufficient_knowledge" in result.prediction["product_gaps"]
    assert result.citations_valid is None
    assert result.prediction["citations_valid"] is None


def test_relationships_not_silently_truncated_without_pin() -> None:
    edges = [{"edge": i} for i in range(25)]
    ask = _FakeAsk(
        '{"impacts": [], "abstained_dimensions": [], '
        '"unsupported_dimensions": [], "no_impact": true, "product_gaps": []}'
    )
    result = run_config_a_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        assemble_fn=lambda request: {},
        list_relationships_fn=lambda project_id, key, filters=None: edges,
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
    )
    assert result.relationships_omitted == 0
    # Query must include all edges when no pin limit.
    request, _ = ask.calls[0]
    assert "edge': 24" in request.query or '"edge": 24' in request.query


def test_build_impact_query_fits_max_input() -> None:
    query, truncated = build_impact_query(
        planning_snapshot={"k": "v"},
        assemble_summary="a" * 5000,
        relationship_summary="b" * 5000,
        max_input_length=1000,
    )
    assert len(query) <= 1000
    assert truncated is True


def test_parse_invalid_answer_abstains_all_dimensions() -> None:
    pred = parse_impact_answer(
        '{"impacts": [{"kind": "work_item", "target_id": "WI-1", '
        '"evidence_refs": ["e1"]}], "abstained_dimensions": ["work_items"], '
        '"unsupported_dimensions": [], "no_impact": false, "product_gaps": []}',
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert set(pred["abstained_dimensions"]) == {
        "work_items",
        "requirements",
        "tests",
        "conflicts",
    }
    assert pred["impacts"] == []
    assert "invalid_model_answer" in pred["product_gaps"]
    assert pred["citations_valid"] is None


def test_parse_missing_evidence_refs_keeps_citations_invalid() -> None:
    answer = (
        '{"impacts": [{"kind": "work_item", "target_id": "W1", '
        '"evidence_refs": []}], "abstained_dimensions": [], '
        '"unsupported_dimensions": [], "no_impact": false, "product_gaps": []}'
    )
    pred = parse_impact_answer(
        answer,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred["citations_valid"] is False
    assert pred["impacts"] == []
    assert "missing_evidence_refs" in pred["product_gaps"]
    assert pred["rejected_answer"] == answer

    ask = _FakeAsk(answer)
    result = run_config_a_case(
        _ctx(),
        planning_snapshot=_snapshot(),
        assemble_fn=lambda request: {},
        list_relationships_fn=lambda project_id, key, filters=None: [],
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
    )
    assert result.citations_valid is False
    assert result.prediction["citations_valid"] is False


def test_parse_cited_then_uncited_impact_keeps_citations_invalid() -> None:
    """Order must not hide an uncited impact behind a non-contract ValueError."""
    answer = (
        '{"impacts": ['
        '{"kind": "work_item", "target_id": "W1", '
        '"evidence_refs": ["e1"], "confidence": "high"}, '
        '{"kind": "work_item", "target_id": "W2", '
        '"evidence_refs": [], "confidence": "high"}'
        '], "abstained_dimensions": [], "unsupported_dimensions": [], '
        '"no_impact": false, "product_gaps": []}'
    )
    pred = parse_impact_answer(
        answer,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred["citations_valid"] is False
    assert pred["impacts"] == []
    assert pred["rejected_answer"] == answer

    uncited_first = (
        '{"impacts": ['
        '{"kind": "work_item", "target_id": "W2", '
        '"evidence_refs": [], "confidence": "high"}, '
        '{"kind": "work_item", "target_id": "W1", '
        '"evidence_refs": ["e1"], "confidence": "high"}'
        '], "abstained_dimensions": [], "unsupported_dimensions": [], '
        '"no_impact": false, "product_gaps": []}'
    )
    pred_uncited_first = parse_impact_answer(
        uncited_first,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred_uncited_first["citations_valid"] is False


@pytest.mark.parametrize(
    "answer",
    [
        "The retrieved evidence is insufficient to answer.",
        '```json\n{"impacts": [}\n```',
        '{"impacts": [{"kind": "work_item", "target_id": "W1", '
        '"evidence_refs": ["e1"], "confidence": "high"}], '
        '"abstained_dimensions": [], "unsupported_dimensions": [], '
        '"no_impact": false, "product_gaps": []}',
    ],
)
def test_parse_malformed_answers_record_invalid_model_answer(answer: str) -> None:
    pred = parse_impact_answer(
        answer,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred["impacts"] == []
    assert "invalid_model_answer" in pred["product_gaps"]
    # Zero-impact / rejected answers: citation validity is NOT_APPLICABLE.
    assert pred["citations_valid"] is None
    assert pred["rejected_answer"] == answer


def test_prompt_hash_mismatch_rejected() -> None:
    pins = _full_pins()
    pins["prompt_content_hashes"] = {IMPACT_PROMPT_KEY: "0" * 64}
    with pytest.raises(ConfigARunnerError, match="prompt_content_hashes"):
        run_config_a_case(
            _ctx(pins=pins),
            planning_snapshot=_snapshot(),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_FakeAsk("{}"),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )


def test_ask_run_model_mismatch_rejected() -> None:
    class _AskWithModel(_FakeAsk):
        def execute(self, request: Any, settings: Any = None) -> _AskResponse:
            self.calls.append((request, settings))

            @dataclass
            class _Run:
                outcome: str
                model: str
                usage: dict[str, int]

            return _AskResponse(
                answer=self.answer,
                run=_Run(
                    outcome=self.outcome,
                    model="OTHER-model",
                    usage={"prompt_tokens": 1, "completion_tokens": 1},
                ),
            )

    with pytest.raises(ConfigARunnerError, match="model"):
        run_config_a_case(
            _ctx(),
            planning_snapshot=_snapshot(),
            assemble_fn=lambda request: {},
            list_relationships_fn=lambda project_id, key, filters=None: [],
            ask=_AskWithModel(
                '{"impacts": [], "abstained_dimensions": [], '
                '"unsupported_dimensions": [], "no_impact": true, '
                '"product_gaps": []}'
            ),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
        )


def test_impact_prompt_lists_allowed_kinds_and_dimensions() -> None:
    from contracts.cases import ALLOWED_IMPACT_KINDS, CORE_DIMENSIONS

    repo = build_spike734_prompt_repository()
    system = repo.all()[IMPACT_PROMPT_KEY].system
    for kind in ALLOWED_IMPACT_KINDS:
        assert kind in system
    for dim in CORE_DIMENSIONS:
        assert dim in system
    assert "evidence_refs" in system
    assert len(impact_prompt_content_hash()) == 64
