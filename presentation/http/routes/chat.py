"""Versioned grounded chat ask route."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from application.contracts import AskRequest
from application.decide_tool_approval import DecideToolApprovalRequest
from application.response_style_policy import ResponseStyle
from composition.progress import CHAT_TURN
from composition.test_design.facade import (
    SourceLocatorView,
)
from domain.models import Message
from application.errors import ToolApprovalNotFoundError
from presentation.http.audit_bridge import emit_workspace_audit
from presentation.http.deps import (
    AskFactoryDep,
    ClearAgentThreadDep,
    SettingsDep,
    ShortTermMemoryRuntimeDep,
    TestDesignFacadeDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses
from presentation.http.operation_tracking import OperationTrackingDep
from presentation.http.schemas import (
    ChatAskRequest,
    ChatAskResponse,
    ChatExportDestinationRequest,
    ChatExportDestinationResponse,
    ToolApprovalDecisionRequest,
    ToolApprovalDecisionResponse,
    chat_workflow_action_response,
    citation_response,
    pending_tool_approval_response,
    run_meta_response,
    tool_run_response,
    tools_used_response,
)

router = APIRouter(prefix="/api/v1", tags=["chat"])


@router.post(
    "/chat/ask",
    responses=problem_responses(405, 409, 422, 500, 502),
)
def chat_ask(
    body: ChatAskRequest,
    ask_factory: AskFactoryDep,
    settings: SettingsDep,
    tracking: OperationTrackingDep,
) -> ChatAskResponse:
    """Run one routed ask turn (TurnRouter decides path before retrieval)."""
    del settings
    with tracking.track(kind=CHAT_TURN):
        return _chat_ask(body, ask_factory)


def _chat_ask(body: ChatAskRequest, ask_factory: AskFactoryDep) -> ChatAskResponse:
    locator_view = None
    if body.source_locator is not None:
        locator_view = SourceLocatorView(
            provider=body.source_locator.provider,
            locator=body.source_locator.locator,
        )

    runtime = body.runtime
    ask = ask_factory(runtime, source_locator=locator_view)
    style = None
    if runtime is not None and runtime.response_style is not None:
        style = ResponseStyle(runtime.response_style)
    request = AskRequest(
        query=body.query,
        history=tuple(
            Message(role=item.role, content=item.content) for item in body.history
        ),
        conversation_id=body.conversation_id,
        response_style=style,
    )
    ask_settings = None if runtime is None else dict(runtime.settings)
    response = ask.execute(request, ask_settings)
    consume = getattr(ask, "consume_tool_run_view", None)
    tool_view = consume() if callable(consume) else None
    pending = None if tool_view is None else getattr(tool_view, "pending_approval", None)
    consume_action = getattr(ask, "consume_workflow_action", None)
    action_view = consume_action() if callable(consume_action) else None
    action = (
        None
        if action_view is None
        else chat_workflow_action_response(action_view)
    )
    return ChatAskResponse(
        answer=response.answer,
        citations=[citation_response(c) for c in response.citations],
        tools_used=tools_used_response(response.tool_outputs),
        run=run_meta_response(response.run),
        tool_run=None if tool_view is None else tool_run_response(tool_view),
        action=action,
        pending_approval=pending_tool_approval_response(pending),
    )


@router.post(
    "/chat/threads/{conversation_id}/approvals/{approval_id}",
    responses=problem_responses(401, 403, 404, 409, 422, 500, 502),
)
def decide_tool_approval(
    conversation_id: str,
    approval_id: str,
    body: ToolApprovalDecisionRequest,
    caller: TrustedCallerDep,
    short_term_memory: ShortTermMemoryRuntimeDep,
    tracking: OperationTrackingDep,
) -> ToolApprovalDecisionResponse:
    """Approve or reject a pending high-impact tool call on this thread."""
    with tracking.track(kind=CHAT_TURN):
        return _decide_tool_approval(
            conversation_id, approval_id, body, caller, short_term_memory
        )


def _decide_tool_approval(
    conversation_id: str,
    approval_id: str,
    body: ToolApprovalDecisionRequest,
    caller: TrustedCallerDep,
    short_term_memory: ShortTermMemoryRuntimeDep,
) -> ToolApprovalDecisionResponse:
    try:
        result = short_term_memory.decide_tool_approval().execute(
            DecideToolApprovalRequest(
                conversation_id=conversation_id,
                approval_id=approval_id,
                decision=body.decision,
            )
        )
    except ToolApprovalNotFoundError:
        emit_workspace_audit(
            get_settings(),
            caller,
            action="chat.deny",
            resource_kind="chat",
            resource_id=None,
            outcome="denied",
            resource_in_trusted_workspace=False,
        )
        raise
    tool_view = None
    take_result = getattr(short_term_memory, "take_approval_result", None)
    raw_result = take_result(approval_id) if callable(take_result) else None
    if raw_result is not None:
        tool_view = _tool_run_view_from_approval_result(raw_result)

    if result.cancelled:
        answer = "Understood. I cancelled the action and did not change anything."
    elif result.pending_approval is not None:
        answer = result.turn.content
    elif tool_view is not None and tool_view.drive_file_id:
        answer = (
            "Export finished. The Markdown file is in your Google Drive "
            "destination."
        )
    elif tool_view is not None and tool_view.calls[0].tool_name == _XRAY_TOOL:
        answer = tool_view.summary
    else:
        # Prefer the resumed turn text so we never claim success after a no-op.
        answer = result.turn.content

    return ToolApprovalDecisionResponse(
        answer=answer,
        cancelled=result.cancelled,
        pending_approval=pending_tool_approval_response(result.pending_approval),
        tool_run=None if tool_view is None else tool_run_response(tool_view),
    )


_XRAY_TOOL = "software_delivery.create_xray_tests"


def _tool_run_view_from_approval_result(raw: str):
    """Best-effort Drive or Xray receipt projection from a resumed tool JSON string."""
    import json

    from composition.software_delivery.tools import SoftwareDeliveryRunView
    from composition.tools.runs import ToolCallView
    from composition.xray_export.receipt import xray_receipt_summary

    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    created_keys = payload.get("created_keys")
    if isinstance(created_keys, list):
        failed = payload.get("failed_count")
        receipt = xray_receipt_summary(
            tuple(key for key in created_keys if isinstance(key, str)),
            failed if isinstance(failed, int) and not isinstance(failed, bool) else 0,
        )
        return SoftwareDeliveryRunView(
            summary=receipt,
            calls=(ToolCallView(_XRAY_TOOL, ok=True, summary=receipt),),
        )
    file_id = payload.get("file_id")
    file_name = payload.get("file_name")
    if not isinstance(file_id, str) and not isinstance(file_name, str):
        return None
    drive_file_id = file_id if isinstance(file_id, str) else ""
    drive_file_name = file_name if isinstance(file_name, str) else ""
    return SoftwareDeliveryRunView(
        summary="Exported test cases to Google Drive",
        calls=(
            ToolCallView(
                "software_delivery.export_test_cases_google_drive",
                ok=True,
                summary="Exported test cases to Google Drive",
            ),
        ),
        drive_file_id=drive_file_id,
        drive_file_name=drive_file_name,
    )


@router.put(
    "/chat/threads/{conversation_id}/export-destination",
    responses=problem_responses(404, 405, 422, 500),
)
def put_chat_export_destination(
    conversation_id: str,
    body: ChatExportDestinationRequest,
    facade: TestDesignFacadeDep,
) -> ChatExportDestinationResponse:
    """Save the Google Drive export folder for this conversation (no upload)."""
    label = facade.set_export_destination(
        conversation_id,
        folder_id=body.folder_id,
        destination_label=body.destination_label,
    )
    return ChatExportDestinationResponse(destination_label=label)


@router.delete(
    "/chat/threads/{conversation_id}/checkpoint",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=problem_responses(422, 500),
    response_class=Response,
)
def clear_chat_thread_checkpoint(
    conversation_id: str,
    clear_thread: ClearAgentThreadDep,
) -> Response:
    """Clear short-term agent checkpoints for ``conversation_id`` (idempotent)."""
    clear_thread.execute(conversation_id=conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
