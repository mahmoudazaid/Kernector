"""Case-safe workspace → Chroma persist directory mapping (#448)."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrastructure.vectorstore.workspace_path import (
    workspace_chroma_dir_name,
    workspace_chroma_persist_path,
)


def test_case_variants_map_to_distinct_directories(tmp_path: Path) -> None:
    acme = workspace_chroma_persist_path(tmp_path, "Acme")
    acme_lower = workspace_chroma_persist_path(tmp_path, "acme")
    assert acme != acme_lower
    assert acme.parent == tmp_path.resolve()
    assert acme_lower.parent == tmp_path.resolve()
    assert acme.name != acme_lower.name


def test_exact_id_is_stable(tmp_path: Path) -> None:
    first = workspace_chroma_persist_path(tmp_path, "ws_local")
    second = workspace_chroma_persist_path(tmp_path, "ws_local")
    assert first == second
    assert first == tmp_path.resolve() / workspace_chroma_dir_name("ws_local")


def test_rejects_invalid_workspace_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="workspace_id"):
        workspace_chroma_persist_path(tmp_path, "../escape")
    with pytest.raises(ValueError, match="workspace_id"):
        workspace_chroma_persist_path(tmp_path, "bad id")
    with pytest.raises(ValueError, match="workspace_id"):
        workspace_chroma_persist_path(tmp_path, "")


def test_dir_name_is_injective_hex_of_exact_id() -> None:
    assert workspace_chroma_dir_name("Acme") == "Acme".encode("utf-8").hex()
    assert workspace_chroma_dir_name("acme") == "acme".encode("utf-8").hex()
    assert workspace_chroma_dir_name("Acme") != workspace_chroma_dir_name("acme")
