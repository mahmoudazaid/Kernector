"""Case-safe workspace → Chroma persist directory mapping (#448)."""

from __future__ import annotations

from pathlib import Path

from infrastructure.catalog.workspace import require_workspace_id


def workspace_chroma_dir_name(workspace_id: str) -> str:
    """Return an injective case-safe directory segment for *workspace_id*.

    Raw ids are not used as the sole segment so ``Acme`` and ``acme`` stay
    distinct on case-insensitive filesystems (APFS / Windows).
    """
    validated = require_workspace_id(workspace_id)
    return validated.encode("utf-8").hex()


def workspace_chroma_persist_path(root: Path, workspace_id: str) -> Path:
    """Resolve ``{root}/{case_safe_dir}`` under *root* for a trusted workspace.

    Args:
        root: Chroma persist root (``CHROMA_PERSIST_PATH``).
        workspace_id: Trusted workspace identity.

    Returns:
        Absolute path strictly under ``root.resolve()``.

    Raises:
        ValueError: *workspace_id* fails the workspace contract, or the
            resolved path would escape *root*.
    """
    dir_name = workspace_chroma_dir_name(workspace_id)
    base = root.resolve()
    candidate = (base / dir_name).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as error:
        raise ValueError(
            "workspace Chroma path must resolve strictly under the persist root"
        ) from error
    if candidate == base:
        raise ValueError(
            "workspace Chroma path must resolve strictly under the persist root"
        )
    return candidate
