"""Poll shared operation progress (ADR 0019 §7, §11)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from application.progress.read import ProgressMembershipRequiredError
from domain.progress import OperationReader
from presentation.http.deps import OperationProgressReaderDep, TrustedCallerDep
from presentation.http.errors import problem_responses
from presentation.http.schemas import (
    OperationProgressResponse,
    operation_progress_response,
)

router = APIRouter(prefix="/api/v1", tags=["operations"])

_NO_STORE = {"Cache-Control": "no-store"}


@router.get(
    "/operations/{operation_id}",
    responses=problem_responses(401, 403, 404, 405, 500),
)
def get_operation_progress(
    operation_id: str,
    response: Response,
    caller: TrustedCallerDep,
    reader: OperationProgressReaderDep,
) -> OperationProgressResponse:
    """Return progress for an operation the caller started in this workspace.

    Unknown, malformed, expired, evicted, other-workspace, and denied ids all
    return the same 404. Responses are never cached.
    """
    try:
        view = reader.execute(
            OperationReader(
                workspace_id=caller.workspace_id,
                principal_id=caller.principal.user_id,
            ),
            operation_id,
        )
    except ProgressMembershipRequiredError as error:
        raise HTTPException(
            status_code=403,
            detail="Workspace membership is required.",
            headers=_NO_STORE,
        ) from error
    if view is None:
        raise HTTPException(status_code=404, headers=_NO_STORE)
    response.headers.update(_NO_STORE)
    return operation_progress_response(view)
