"""HTTP routes for workspace-scoped contract revisions (#737)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from application.contract_change.revisions import (
    GetContractRevisionRequest,
    GetContractRevisionSelectionRequest,
    IngestContractRevisionRequest,
    ListContractRevisionsRequest,
    SelectContractRevisionPairRequest,
)
from application.errors import ContractRevisionNotFoundError, InputRejectedError
from domain.contract_change.models import ReferencedContractDocument
from domain.errors import DomainValidationError
from presentation.http.deps import (
    AuthorizationPolicyDep,
    ContractRevisionUseCasesDep,
    ProjectAccessPolicyDep,
    RoleAssignmentsDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import (
    MissingUploadFileError,
    UploadTooLargeError,
    problem_responses,
)
from presentation.http.routes.projects import _require_project_permission
from presentation.http.schemas import (
    ContractRevisionListResponse,
    ContractRevisionResponse,
    ContractRevisionSelectionBody,
    ContractRevisionSelectionResponse,
    contract_revision_metadata_response,
    contract_revision_response,
)

router = APIRouter(prefix="/api/v1", tags=["contract-revisions"])

_MEDIA_HINTS = frozenset({"json", "yaml", "unknown"})
_DECLARED_FORMATS = frozenset(
    {"swagger_2", "openapi_3_0", "openapi_3_1", "unknown"}
)
# Primary plus companions. Matches the bundler's distinct-file cap.
_MAX_REVISION_UPLOAD_FILES = 64


def _as_list(value: list[str] | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _as_uploads(
    value: list[UploadFile] | UploadFile | None,
) -> list[UploadFile]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _read_bytes(
    upload: UploadFile,
    *,
    max_upload_bytes: int,
    remaining: list[int],
) -> bytes:
    """Read one upload against the per-file cap and the shared request budget.

    A file that exceeds ``max_upload_bytes`` by itself is a per-file rejection.
    A file that fits the per-file cap but exceeds the remaining shared budget
    is a request-level rejection.

    Args:
        upload (UploadFile): Multipart part to read.
        max_upload_bytes (int): Per-file and request byte cap.
        remaining (list[int]): Mutable remaining request budget. Index 0 is
            decremented by the bytes read.

    Returns:
        bytes: The file contents.

    Raises:
        UploadTooLargeError: The file or remaining budget is exceeded.
        MissingUploadFileError: The part is empty.
    """
    advisory = upload.size
    if advisory is not None:
        if advisory > max_upload_bytes:
            raise UploadTooLargeError.for_file(
                limit_bytes=max_upload_bytes,
                actual_bytes=advisory,
            )
        if advisory > remaining[0]:
            raise UploadTooLargeError.for_request(
                limit_bytes=max_upload_bytes,
            )
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = upload.file.read(65_536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_upload_bytes:
            raise UploadTooLargeError.for_file(
                limit_bytes=max_upload_bytes,
                actual_bytes=total,
            )
        if total > remaining[0]:
            raise UploadTooLargeError.for_request(
                limit_bytes=max_upload_bytes,
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise MissingUploadFileError()
    remaining[0] -= len(content)
    return content


def _companions(
    uploads: list[UploadFile],
    paths: list[str],
    *,
    max_upload_bytes: int,
    remaining: list[int],
) -> tuple[ReferencedContractDocument, ...]:
    if not uploads and not paths:
        return ()
    if len(uploads) != len(paths):
        raise InputRejectedError("companion files and paths must match")
    if 1 + len(uploads) > _MAX_REVISION_UPLOAD_FILES:
        raise InputRejectedError("too many companion files")
    documents: list[ReferencedContractDocument] = []
    for upload, relative_path in zip(uploads, paths, strict=True):
        try:
            documents.append(
                ReferencedContractDocument(
                    relative_path=_strip_leading_dot_slash(relative_path),
                    raw_bytes=_read_bytes(
                        upload,
                        max_upload_bytes=max_upload_bytes,
                        remaining=remaining,
                    ),
                )
            )
        except DomainValidationError as error:
            raise InputRejectedError("companion path is invalid") from error
    return tuple(documents)


def _strip_leading_dot_slash(path: str) -> str:
    """Strip leading ``./`` segments before constructing a companion path.

    Args:
        path (str): Caller-supplied companion path.

    Returns:
        str: The path with every leading ``./`` removed. Other D2 path
        rules are left to ``ReferencedContractDocument``.
    """
    while path.startswith("./"):
        path = path[2:]
    return path


def _choice(
    value: str,
    *,
    allowed: frozenset[str],
    name: str,
) -> str:
    if value not in allowed:
        raise InputRejectedError(f"{name} is invalid")
    return value


@router.post(
    "/projects/{project_id}/contracts/{contract_id}/revisions",
    status_code=201,
    response_model=ContractRevisionResponse,
    responses={
        200: {
            "description": "Existing revision for the same fingerprint",
            "model": ContractRevisionResponse,
        },
        **problem_responses(401, 403, 404, 413, 422, 500),
    },
)
def ingest_contract_revision(
    project_id: str,
    contract_id: str,
    caller: TrustedCallerDep,
    access_policy: ProjectAccessPolicyDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    use_cases: ContractRevisionUseCasesDep,
    file: Annotated[UploadFile | None, File()] = None,
    companions: Annotated[list[UploadFile] | None, File()] = None,
    companion_paths: Annotated[list[str] | None, Form()] = None,
    source_type: Annotated[str, Form()] = "",
    source_id: Annotated[str, Form()] = "",
    media_hint: Annotated[
        Literal["json", "yaml", "unknown"], Form()
    ] = "unknown",
    declared_format: Annotated[
        Literal["swagger_2", "openapi_3_0", "openapi_3_1", "unknown"],
        Form(),
    ] = "unknown",
) -> JSONResponse:
    """Ingest one contract document as a new or existing revision."""
    _require_project_permission(
        caller,
        access_policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.write",
    )
    if file is None or not file.filename:
        raise MissingUploadFileError()
    settings = get_settings()
    remaining = [settings.max_upload_bytes]
    original = _read_bytes(
        file,
        max_upload_bytes=settings.max_upload_bytes,
        remaining=remaining,
    )
    referenced = _companions(
        _as_uploads(companions),
        _as_list(companion_paths),
        max_upload_bytes=settings.max_upload_bytes,
        remaining=remaining,
    )
    try:
        result = use_cases.ingest.execute(
            IngestContractRevisionRequest(
                project_id=project_id,
                contract_id=contract_id,
                original_bytes=original,
                source_type=source_type,
                source_id=source_id,
                caller=caller,
                media_hint=_choice(
                    media_hint, allowed=_MEDIA_HINTS, name="media_hint"
                ),  # type: ignore[arg-type]
                declared_format=_choice(
                    declared_format,
                    allowed=_DECLARED_FORMATS,
                    name="declared_format",
                ),  # type: ignore[arg-type]
                referenced_documents=referenced,
            )
        )
    except ContractRevisionNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    body = contract_revision_response(result.revision)
    return JSONResponse(
        status_code=201 if result.created else 200,
        content=body.model_dump(mode="json"),
    )


@router.get(
    "/projects/{project_id}/contracts/{contract_id}/revisions",
    response_model=ContractRevisionListResponse,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def list_contract_revisions(
    project_id: str,
    contract_id: str,
    caller: TrustedCallerDep,
    access_policy: ProjectAccessPolicyDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    use_cases: ContractRevisionUseCasesDep,
) -> ContractRevisionListResponse:
    """List stored revisions oldest first."""
    _require_project_permission(
        caller,
        access_policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.read",
    )
    try:
        revisions = use_cases.list_revisions.execute(
            ListContractRevisionsRequest(
                project_id=project_id,
                contract_id=contract_id,
                caller=caller,
            )
        )
    except ContractRevisionNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    return ContractRevisionListResponse(
        revisions=[
            contract_revision_metadata_response(item) for item in revisions
        ]
    )


@router.get(
    "/projects/{project_id}/contracts/{contract_id}/revisions/{revision_id}",
    response_model=ContractRevisionResponse,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def get_contract_revision(
    project_id: str,
    contract_id: str,
    revision_id: str,
    caller: TrustedCallerDep,
    access_policy: ProjectAccessPolicyDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    use_cases: ContractRevisionUseCasesDep,
) -> ContractRevisionResponse:
    """Return one stored revision."""
    _require_project_permission(
        caller,
        access_policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.read",
    )
    try:
        revision = use_cases.get_revision.execute(
            GetContractRevisionRequest(
                project_id=project_id,
                contract_id=contract_id,
                revision_id=revision_id,
                caller=caller,
            )
        )
    except ContractRevisionNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    return contract_revision_response(revision)


@router.put(
    "/projects/{project_id}/contracts/{contract_id}/selection",
    response_model=ContractRevisionSelectionResponse,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def select_contract_revision_pair(
    project_id: str,
    contract_id: str,
    body: ContractRevisionSelectionBody,
    caller: TrustedCallerDep,
    access_policy: ProjectAccessPolicyDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    use_cases: ContractRevisionUseCasesDep,
) -> ContractRevisionSelectionResponse:
    """Store an explicit baseline → candidate pair."""
    _require_project_permission(
        caller,
        access_policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.write",
    )
    try:
        selected = use_cases.select_pair.execute(
            SelectContractRevisionPairRequest(
                project_id=project_id,
                contract_id=contract_id,
                baseline_revision_id=body.baseline_revision_id,
                candidate_revision_id=body.candidate_revision_id,
                caller=caller,
            )
        )
    except ContractRevisionNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    return ContractRevisionSelectionResponse(
        baseline_revision_id=selected.baseline_revision_id,
        candidate_revision_id=selected.candidate_revision_id,
    )


@router.get(
    "/projects/{project_id}/contracts/{contract_id}/selection",
    response_model=ContractRevisionSelectionResponse,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def get_contract_revision_selection(
    project_id: str,
    contract_id: str,
    caller: TrustedCallerDep,
    access_policy: ProjectAccessPolicyDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    use_cases: ContractRevisionUseCasesDep,
) -> ContractRevisionSelectionResponse:
    """Return the stored pair, or 404 when unset."""
    _require_project_permission(
        caller,
        access_policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.read",
    )
    try:
        selected = use_cases.get_selection.execute(
            GetContractRevisionSelectionRequest(
                project_id=project_id,
                contract_id=contract_id,
                caller=caller,
            )
        )
    except ContractRevisionNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    return ContractRevisionSelectionResponse(
        baseline_revision_id=selected.baseline_revision_id,
        candidate_revision_id=selected.candidate_revision_id,
    )
