"""Chat ask/approval progress: awaiting_input, separate approval op, stage emits (ADR 0019 §4, §6)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pytest

from application.ask_general import AskGeneral
from application.ask_knowledge import AskKnowledge
from application.ask_service import AskService
from application.contracts import AskRequest, AskResponse, RewriteRetrieveResponse
from application.decide_tool_approval import DecideToolApproval, DecideToolApprovalRequest
from application.progress.reporting import clear_active_operation
from application.turn_routing import WorkflowReadiness, WorkflowSignalResult
from composition.chat.tool_augmented_ask import ToolAugmentedAsk, ToolRunOutcome
from composition.progress.vocabulary import CHAT_TURN
from composition.software_delivery.agent import _BoundTool
from domain.errors import ToolApprovalNotFoundError
from domain.knowledge import (
    DocumentChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from domain.models import AgentTurnResult, AskResult, Message, PromptVariant
from domain.progress import OperationStatus
from domain.tool_approval import Decision, PendingToolApproval, ToolApprovalDecisionLedger
from test.application.progress.recording import (
    OP,
    OWNER,
    RecordingProgressStore,
    default_lifecycle,
    dedupe,
)

SECRET_QUERY = "export the SECRET-ROADMAP titles please"


@pytest.fixture(autouse=True)
def _clean_context() -> None:
    clear_active_operation()
    yield
    clear_active_operation()


@pytest.fixture
def progress() -> RecordingProgressStore:
    return RecordingProgressStore()


def _pending() -> PendingToolApproval:
    return PendingToolApproval(
        approval_id="appr-1",
        tool_name="software_delivery.export_test_cases_google_drive",
        title="Export test cases to Google Drive",
        summary="Write a Markdown file.",
    )


class _Chat:
    def complete(
        self,
        system: str,
        messages: Sequence[Message],
        settings: Mapping[str, object],
    ) -> AskResult:
        return AskResult(content="answer", model="m", latency_ms=1, settings=dict(settings))


class _Retrieve:
    def execute(self, request: object) -> RewriteRetrieveResponse:
        hit = ScoredChunk(
            chunk=DocumentChunk(
                metadata=SourceMetadata(SourceReference("d1", SourceType.KNOWLEDGE_DOCUMENT), title="t"),
                index=0,
                content="restart the worker",
            ),
            score=0.9,
        )
        return RewriteRetrieveResponse(hits=(hit,), original_query="q", rewritten_query="q")


class _Prompts:
    def all(self) -> Mapping[str, PromptVariant]:
        return {}

    def default_key(self) -> str | None:
        return None


def _grounded() -> AskKnowledge:
    return AskKnowledge(
        _Retrieve(),  # type: ignore[arg-type]
        AskService(_Chat()),
        _Prompts(),
        default_retrieval_limit=5,
        relevance_threshold=0.5,
        max_input_length=10_000,
    )


class _Runner:
    def __init__(self, outcome: ToolRunOutcome) -> None:
        self.outcome = outcome

    def run(self, *args: object, **kwargs: object) -> ToolRunOutcome:
        return self.outcome


def _signal(hint: str = "drive_export"):
    result = WorkflowSignalResult(
        workflow_hint=hint, readiness=WorkflowReadiness.READY, reason="workflow_ready"
    )
    return lambda request: result


def _incomplete_signal():
    result = WorkflowSignalResult(
        workflow_hint="test_design",
        readiness=WorkflowReadiness.INCOMPLETE,
        reason="missing_fields",
        missing_fields=("issue_locator",),
        clarification_context={"workflow_hint": "test_design", "missing_fields": ("issue_locator",)},
    )
    return lambda request: result


def test_grounded_turn_reports_routing_retrieving_generating(progress: RecordingProgressStore) -> None:
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="x")),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        response = wrapper.execute(AskRequest(query="How do I restart the worker process?"))
    assert response.answer == "answer"
    assert dedupe(progress.stages) == ["routing", "retrieving", "generating"]
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_general_turn_reports_routing_generating(progress: RecordingProgressStore) -> None:
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="x")),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        wrapper.execute(AskRequest(query="Brainstorm three creative taglines for a coffee brand"))
    assert dedupe(progress.stages) == ["routing", "generating"]


def test_clarification_turn_reports_clarifying(progress: RecordingProgressStore) -> None:
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="x")),
        signals=(_incomplete_signal(),),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        wrapper.execute(AskRequest(query="design test"))
    assert dedupe(progress.stages) == ["routing", "clarifying"]


def test_hitl_pause_ends_ask_as_awaiting_input_terminal(progress: RecordingProgressStore) -> None:
    pending = _pending()
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="Review and approve.", pending_approval=pending)),
        signals=(_signal(),),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        response = wrapper.execute(AskRequest(query=SECRET_QUERY, conversation_id="conv-1"))
    assert response.answer == "Review and approve."
    assert dedupe(progress.stages) == ["routing", "planning_tool"]
    snapshot = progress.snapshot()
    assert snapshot is not None
    assert snapshot.status is OperationStatus.AWAITING_INPUT
    assert snapshot.stage == "awaiting_approval"
    assert snapshot.completed_at is not None
    assert snapshot.subject is None
    assert "SECRET-ROADMAP" not in repr(snapshot)
    assert "appr-1" not in repr(snapshot)


def test_tool_turn_without_approval_succeeds(progress: RecordingProgressStore) -> None:
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="done")),
        signals=(_signal(),),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        wrapper.execute(AskRequest(query=SECRET_QUERY, conversation_id="conv-1"))
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_bound_tool_reports_running_tool(progress: RecordingProgressStore) -> None:
    results: list[str] = []
    tool = _BoundTool(
        "software_delivery.export_test_cases_google_drive",
        "Export",
        lambda name, args: '{"file_id": "f1"}',
        {"folder_id": "SECRET-FOLDER"},
        results.append,
    )
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        tool.run({})
    assert progress.stages == ["running_tool"]
    assert results == ['{"file_id": "f1"}']
    assert "SECRET-FOLDER" not in repr(progress.snapshot())


@dataclass
class _Resumer:
    turn: AgentTurnResult
    not_found: bool = False
    calls: int = 0

    def resume_approval(
        self, *, conversation_id: str, approval_id: str, decision: Decision
    ) -> AgentTurnResult:
        self.calls += 1
        if self.not_found:
            raise ToolApprovalNotFoundError("No pending approval for this conversation.")
        return self.turn


def _decide(resumer: _Resumer, ledger: ToolApprovalDecisionLedger, decision: Decision):
    return DecideToolApproval(resumer=resumer, ledger=ledger).execute(
        DecideToolApprovalRequest(conversation_id="conv-1", approval_id="appr-1", decision=decision)
    )


def test_approval_rejection_is_cancelled_with_approval_rejected(
    progress: RecordingProgressStore,
) -> None:
    resumer = _Resumer(AgentTurnResult(content="cancelled"))
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        result = _decide(resumer, ToolApprovalDecisionLedger(), "reject")
    assert result.cancelled is True
    snapshot = progress.snapshot()
    assert snapshot is not None
    assert snapshot.status is OperationStatus.CANCELLED
    assert snapshot.error_code == "approval_rejected"


def test_approval_approve_succeeds_as_separate_operation(progress: RecordingProgressStore) -> None:
    other = "0f1e2d3c-4b5a-4968-8776-655443322110"
    lifecycle = default_lifecycle(progress)
    pending_wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="approve?", pending_approval=_pending())),
        signals=(_signal(),),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    with lifecycle.track(OWNER, kind=CHAT_TURN, operation_id=OP):
        pending_wrapper.execute(AskRequest(query=SECRET_QUERY, conversation_id="conv-1"))
    resumer = _Resumer(AgentTurnResult(content="done"))
    with lifecycle.track(OWNER, kind=CHAT_TURN, operation_id=other):
        _decide(resumer, ToolApprovalDecisionLedger(), "approve")
    ask = progress.get(OWNER.workspace_id, OP)
    approval = progress.get(OWNER.workspace_id, other)
    assert ask is not None and ask.status is OperationStatus.AWAITING_INPUT
    assert approval is not None and approval.status is OperationStatus.SUCCEEDED


def test_chained_pending_approval_ends_approval_op_awaiting_input(
    progress: RecordingProgressStore,
) -> None:
    resumer = _Resumer(AgentTurnResult(content="next", pending_approval=_pending()))
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        result = _decide(resumer, ToolApprovalDecisionLedger(), "approve")
    assert result.pending_approval is not None
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.AWAITING_INPUT


def test_replayed_reject_still_cancels_and_never_reinvokes_semantics(
    progress: RecordingProgressStore,
) -> None:
    ledger = ToolApprovalDecisionLedger()
    ledger.record("appr-1", "reject")
    resumer = _Resumer(AgentTurnResult(content="cancelled"))
    with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
        result = _decide(resumer, ledger, "reject")
    assert result.cancelled is True
    assert resumer.calls == 1
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.CANCELLED


def test_unknown_approval_fails_progress_and_keeps_rollback(
    progress: RecordingProgressStore,
) -> None:
    ledger = ToolApprovalDecisionLedger()
    with pytest.raises(ToolApprovalNotFoundError):
        with default_lifecycle(progress).track(OWNER, kind=CHAT_TURN, operation_id=OP):
            _decide(_Resumer(AgentTurnResult(content="x"), not_found=True), ledger, "approve")
    assert ledger.recorded("appr-1") is None
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.FAILED


def test_untracked_chat_behaviour_is_unchanged() -> None:
    wrapper = ToolAugmentedAsk(
        _grounded(),
        runner=_Runner(ToolRunOutcome(answer="approve?", pending_approval=_pending())),
        signals=(_signal(),),
        ask_general=AskGeneral(AskService(_Chat())),
    )
    response = wrapper.execute(AskRequest(query=SECRET_QUERY, conversation_id="conv-1"))
    assert isinstance(response, AskResponse)
    assert response.answer == "approve?"
    result = _decide(_Resumer(AgentTurnResult(content="cancelled")), ToolApprovalDecisionLedger(), "reject")
    assert result.cancelled is True
