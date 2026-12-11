"""Uploaded-document HTTP routes (list / create / version / delete / chunks)."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

from typing import Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response

from composition import UnsupportedPreviewFormatError
from composition import UPLOAD_CONTENT_TYPE_BY_FORMAT
from composition import unsupported_upload_type_detail
from composition.errors import UnknownUploadedDocumentError
from composition.progress import DOCUMENT_INGEST
from domain.knowledge import SourceReference, SourceType, UploadPayload
from presentation.http.audit_bridge import emit_workspace_audit
from presentation.http.deps import DocumentOperationsDep, TrustedCallerDep, get_settings
from presentation.http.operation_tracking import OperationTrackingDep
from presentation.http.errors import (
    MissingUploadFileError,
    UnsupportedDocumentTypeError,
    UploadTooLargeError,
    problem_responses,
)
from presentation.http.schemas import (
    CatalogDocumentResponse,
    CreatedDocumentResponse,
    DocumentChunkListResponse,
    DocumentListResponse,
    HubSourceType,
    catalog_document_response,
    created_document_response,
    document_chunk_response,
)

router = APIRouter(prefix="/api/v1", tags=["documents"])

_SOURCE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PREVIEW_CONTENT_SECURITY_POLICY = "default-src 'none'; sandbox"
_DOWNLOAD_CONTENT_SECURITY_POLICY = "default-src 'none'"
_DOWNLOAD_FALLBACK_TYPE = "application/octet-stream"
_DEFAULT_CHUNK_LIMIT = 50
_MAX_CHUNK_LIMIT = 200


def _content_success_response(
    description: str, *, include_octet_stream: bool = False
) -> dict:
    media_types = set(UPLOAD_CONTENT_TYPE_BY_FORMAT.values())
    if include_octet_stream:
        media_types.add(_DOWNLOAD_FALLBACK_TYPE)
    return {
        "description": description,
        "content": {
            media_type: {"schema": {"type": "string", "format": "binary"}}
            for media_type in media_types
        },
    }


def _require_source_id(source_id: str) -> str:
    """Reject blank/whitespace path segments before domain construction."""
    if not source_id.strip():
        raise RequestValidationError(
            [
                {
                    "type": "string_too_short",
                    "loc": ("path", "source_id"),
                    "msg": "source_id must not be blank",
                    "input": source_id,
                }
            ]
        )
    return source_id


def _require_blob_source_id(source_id: str) -> str:
    """Reject IDs that cannot be used as a blob-store path segment."""
    if _SOURCE_ID_PATTERN.fullmatch(source_id) is None:
        raise RequestValidationError(
            [
                {
                    "type": "string_pattern_mismatch",
                    "loc": ("path", "source_id"),
                    "msg": "source_id must be 1-64 URL-safe identifier characters",
                    "input": source_id,
                }
            ]
        )
    return source_id


def _download_filename(file_name: str) -> str:
    basename = Path(file_name).name.strip()
    if not basename:
        basename = "document"
    return basename.replace('"', "_").replace("\r", "_").replace("\n", "_")


def _content_disposition(disposition: str, file_name: str) -> str:
    filename = _download_filename(file_name)
    ascii_name = "".join(char if ord(char) < 128 else "_" for char in filename)
    escaped = ascii_name.replace("\\", "_")
    value = f'{disposition}; filename="{escaped}"'
    if ascii_name != filename:
        value += f"; filename*=UTF-8''{quote(filename, safe='')}"
    return value


def _document_content_response(
    ops: DocumentOperationsDep,
    caller: TrustedCallerDep,
    source_id: str,
    *,
    disposition: str,
    for_preview: bool,
) -> Response:
    source_id = _require_blob_source_id(source_id)
    try:
        row, payload = ops.get_content(source_id)
    except UnknownUploadedDocumentError:
        emit_workspace_audit(
            get_settings(),
            caller,
            action="catalog.deny",
            resource_kind="document",
            resource_id=source_id,
            outcome="denied",
            resource_in_trusted_workspace=False,
        )
        raise
    media_type = UPLOAD_CONTENT_TYPE_BY_FORMAT.get(row.content_format or "")
    if media_type is None:
        if for_preview:
            raise UnsupportedPreviewFormatError(
                "Preview is not available for this document format."
            )
        media_type = _DOWNLOAD_FALLBACK_TYPE
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Content-Disposition": _content_disposition(
            disposition, row.file_name
        ),
        "Content-Security-Policy": (
            _PREVIEW_CONTENT_SECURITY_POLICY
            if for_preview
            else _DOWNLOAD_CONTENT_SECURITY_POLICY
        ),
    }
    return Response(
        content=bytes(payload.content),
        media_type=media_type,
        headers=headers,
    )


def _read_upload(
    upload: UploadFile | None,
    *,
    max_upload_bytes: int,
    supported_suffixes: frozenset[str],
) -> UploadPayload:
    """Validate multipart file and return an application payload."""
    if upload is None or not upload.filename:
        raise MissingUploadFileError()

    advisory = upload.size
    if advisory is not None and advisory > max_upload_bytes:
        raise UploadTooLargeError.for_file(
            limit_bytes=max_upload_bytes,
            actual_bytes=advisory,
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
        chunks.append(chunk)
    content = b"".join(chunks)
    if len(content) == 0:
        raise MissingUploadFileError()

    suffix = Path(upload.filename).suffix.lower()
    if suffix not in supported_suffixes:
        raise UnsupportedDocumentTypeError(
            unsupported_upload_type_detail(suffix)
        )
    return UploadPayload(file_name=upload.filename, content=content)


@router.get(
    "/documents",
    responses=problem_responses(405, 500),
)
def list_documents(ops: DocumentOperationsDep) -> DocumentListResponse:
    """Return upload and Google Drive catalog rows for the documents UI."""
    documents = ops.list()
    return DocumentListResponse(
        documents=[catalog_document_response(doc) for doc in documents],
    )


@router.post(
    "/documents",
    status_code=201,
    responses=problem_responses(405, 409, 413, 422, 500),
)
def create_document(
    ops: DocumentOperationsDep,
    tracking: OperationTrackingDep,
    file: UploadFile | None = File(default=None),
    on_duplicate: Literal["reject", "keep_separate"] | None = Form(default=None),
) -> CreatedDocumentResponse:
    """Upload a new document; always allocates a system-managed source ID."""
    with tracking.track(kind=DOCUMENT_INGEST):
        payload = _read_upload(
            file,
            max_upload_bytes=ops.max_upload_bytes,
            supported_suffixes=ops.supported_suffixes,
        )
        result = ops.create(payload, on_duplicate or "reject")
        return created_document_response(result.document)


@router.get(
    "/documents/{source_id:path}/content",
    response_class=Response,
    responses={
        200: _content_success_response("Original document content"),
        **problem_responses(404, 405, 422, 500),
    },
)
def get_document_content(
    source_id: str, ops: DocumentOperationsDep, caller: TrustedCallerDep
) -> Response:
    """Return original uploaded bytes for inline display."""
    return _document_content_response(
        ops, caller, source_id, disposition="inline", for_preview=True
    )


@router.get(
    "/documents/{source_id:path}/download",
    response_class=Response,
    responses={
        200: _content_success_response(
            "Original document download", include_octet_stream=True
        ),
        **problem_responses(404, 405, 422, 500),
    },
)
def download_document(
    source_id: str, ops: DocumentOperationsDep, caller: TrustedCallerDep
) -> Response:
    """Return original uploaded bytes as an attachment."""
    return _document_content_response(
        ops, caller, source_id, disposition="attachment", for_preview=False
    )


@router.get(
    "/documents/{source_id:path}/chunks",
    responses=problem_responses(404, 405, 422, 500),
)
def list_document_chunks(
    source_id: str,
    ops: DocumentOperationsDep,
    caller: TrustedCallerDep,
    source_type: HubSourceType = Query(...),
    limit: int = Query(
        default=_DEFAULT_CHUNK_LIMIT,
        ge=1,
        le=_MAX_CHUNK_LIMIT,
    ),
    offset: int = Query(default=0, ge=0),
) -> DocumentChunkListResponse:
    """Return a page of stored chunks for one catalogued source."""
    source_id = _require_source_id(source_id)
    try:
        page = ops.list_chunks(
            SourceReference(source_id, source_type),
            limit=limit,
            offset=offset,
        )
    except UnknownUploadedDocumentError:
        emit_workspace_audit(
            get_settings(),
            caller,
            action="retrieval.deny",
            resource_kind="document",
            resource_id=source_id,
            outcome="denied",
            resource_in_trusted_workspace=False,
        )
        raise
    return DocumentChunkListResponse(
        chunks=[document_chunk_response(chunk) for chunk in page.chunks],
        has_more=page.has_more,
    )


@router.post(
    "/documents/{source_id:path}/version",
    responses=problem_responses(404, 405, 409, 413, 422, 500),
)
def update_document_version(
    source_id: str,
    ops: DocumentOperationsDep,
    tracking: OperationTrackingDep,
    file: UploadFile | None = File(default=None),
) -> CatalogDocumentResponse:
    """Apply a confirmed content version under the same source ID."""
    source_id = _require_source_id(source_id)
    with tracking.track(kind=DOCUMENT_INGEST, subject=source_id):
        payload = _read_upload(
            file,
            max_upload_bytes=ops.max_upload_bytes,
            supported_suffixes=ops.supported_suffixes,
        )
        document = ops.update_document_version(
            SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
            payload,
        )
        return catalog_document_response(document)


@router.delete(
    "/documents/{source_id:path}",
    status_code=204,
    responses=problem_responses(405, 409, 422, 500),
)
def delete_document(source_id: str, ops: DocumentOperationsDep) -> Response:
    """Delete chunks and catalog row. Unknown IDs are a deliberate 204 no-op.

    ``source_id`` uses a path converter so GitHub ids that contain ``/``
    (``owner/repo:path/to/file``) still route after percent-decoding.
    """
    source_id = _require_source_id(source_id)
    ops.delete(SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT))
    return Response(status_code=204)
