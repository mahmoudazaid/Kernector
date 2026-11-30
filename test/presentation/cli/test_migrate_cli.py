"""Compose oneshot migrate orchestrator (#486/#448)."""

from __future__ import annotations

import io
from contextlib import redirect_stderr

from presentation.cli.migrate import main


def test_migrate_runs_sqlite_then_chroma_with_env_owner(
    monkeypatch,
) -> None:
    calls: list[tuple[str, list[str]]] = []

    def sqlite(argv=None, **_kwargs):
        calls.append(("sqlite", list(argv or [])))
        return 0

    def chroma(argv=None, **_kwargs):
        calls.append(("chroma", list(argv or [])))
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert main([], run_sqlite=sqlite, run_chroma=chroma) == 0
    assert calls == [
        ("sqlite", []),
        ("chroma", ["--owner", "local"]),
    ]


def test_migrate_stops_when_sqlite_fails(monkeypatch) -> None:
    chroma_calls: list[object] = []

    def sqlite(argv=None, **_kwargs):
        del argv
        return 2

    def chroma(argv=None, **_kwargs):
        chroma_calls.append(argv)
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert main([], run_sqlite=sqlite, run_chroma=chroma) == 2
    assert chroma_calls == []


def test_migrate_requires_workspace_id_for_chroma() -> None:
    def sqlite(argv=None, **_kwargs):
        del argv
        return 0

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main(
            [],
            run_sqlite=sqlite,
            run_chroma=lambda *a, **k: 0,
            getenv=lambda _key: None,
        )
    assert code == 2
    assert "DOCUMENT_CATALOG_WORKSPACE_ID" in stderr.getvalue()
