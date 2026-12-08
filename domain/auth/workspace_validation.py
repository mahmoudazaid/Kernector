"""Pure validation for creating a workspace (#583)."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Keep aligned with infrastructure.catalog.workspace (ADR 0006).
_WORKSPACE_ID = re.compile(r"[A-Za-z0-9_-]+")
_MAX_WORKSPACE_ID_LENGTH = 64
_MAX_WORKSPACE_NAME_LENGTH = 128
_CONTROL_OR_NEWLINE = re.compile(r"[\x00-\x1f\x7f]")


class WorkspaceValidationError(ValueError):
    """Raised when new-workspace id or name fails validation."""


class DuplicateWorkspaceError(LookupError):
    """A workspace with the same id already exists (#583)."""


@dataclass(frozen=True, slots=True)
class NewWorkspace:
    """Normalized workspace id and display name ready for persistence."""

    workspace_id: str
    name: str


def accepted_workspace_id(workspace_id: str) -> str | None:
    """Return the stripped id when it passes slug rules; otherwise ``None``.

    Used so lifecycle audit stores ``workspace_id`` only after slug validation
    and never raw invalid payloads (#583).
    """
    cleaned_id = workspace_id.strip()
    if (
        not cleaned_id
        or len(cleaned_id) > _MAX_WORKSPACE_ID_LENGTH
        or not _WORKSPACE_ID.fullmatch(cleaned_id)
    ):
        return None
    return cleaned_id


def validate_new_workspace(workspace_id: str, name: str) -> NewWorkspace:
    """Strip and validate *workspace_id* and *name* for create.

    Id must fullmatch ``[A-Za-z0-9_-]+`` and be at most 64 characters.
    Name is trimmed to 1–128 Unicode characters with no control/newline chars.
    """
    cleaned_id = accepted_workspace_id(workspace_id)
    if cleaned_id is None:
        raise WorkspaceValidationError(
            "workspace_id must fullmatch [A-Za-z0-9_-]+ and be at most 64 characters"
        )

    cleaned_name = name.strip()
    if not cleaned_name:
        raise WorkspaceValidationError("name is required")
    if len(cleaned_name) > _MAX_WORKSPACE_NAME_LENGTH:
        raise WorkspaceValidationError(
            f"name must be at most {_MAX_WORKSPACE_NAME_LENGTH} characters"
        )
    if _CONTROL_OR_NEWLINE.search(cleaned_name):
        raise WorkspaceValidationError(
            "name must not contain control or newline characters"
        )

    return NewWorkspace(workspace_id=cleaned_id, name=cleaned_name)
