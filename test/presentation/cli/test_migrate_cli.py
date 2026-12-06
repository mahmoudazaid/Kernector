"""Compose oneshot migrate orchestrator (#486/#448/#520/#466/#567)."""

from __future__ import annotations

import io
from contextlib import redirect_stderr

from presentation.cli.migrate import main


def test_migrate_runs_sqlite_jira_deployment_ai_env_ai_then_chroma_with_env_owner(
    monkeypatch,
) -> None:
    calls: list[tuple[str, list[str]]] = []

    def sqlite(argv=None, **_kwargs):
        calls.append(("sqlite", list(argv or [])))
        return 0

    def jira(argv=None, **_kwargs):
        calls.append(("jira", list(argv or [])))
        return 0

    def deployment_ai(argv=None, **_kwargs):
        calls.append(("deployment_ai", list(argv or [])))
        return 0

    def env_ai(argv=None, **_kwargs):
        calls.append(("env_ai", list(argv or [])))
        return 0

    def chroma(argv=None, **_kwargs):
        calls.append(("chroma", list(argv or [])))
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    monkeypatch.setenv("DEPLOYMENT_AI_FROM_WORKSPACE", "ws-a")
    assert (
        main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=chroma,
        )
        == 0
    )
    assert calls == [
        ("sqlite", []),
        ("jira", []),
        ("deployment_ai", ["--from-workspace", "ws-a"]),
        ("env_ai", []),
        ("chroma", ["--owner", "local"]),
    ]


def test_migrate_stops_when_sqlite_fails(monkeypatch) -> None:
    later_calls: list[object] = []

    def sqlite(argv=None, **_kwargs):
        del argv
        return 2

    def jira(argv=None, **_kwargs):
        later_calls.append(("jira", argv))
        return 0

    def deployment_ai(argv=None, **_kwargs):
        later_calls.append(("deployment_ai", argv))
        return 0

    def env_ai(argv=None, **_kwargs):
        later_calls.append(("env_ai", argv))
        return 0

    def chroma(argv=None, **_kwargs):
        later_calls.append(("chroma", argv))
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert (
        main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=chroma,
        )
        == 2
    )
    assert later_calls == []


def test_migrate_stops_when_jira_fails_skips_ai_and_chroma(monkeypatch) -> None:
    later_calls: list[object] = []

    def sqlite(argv=None, **_kwargs):
        del argv
        return 0

    def jira(argv=None, **_kwargs):
        del argv
        return 2

    def deployment_ai(argv=None, **_kwargs):
        later_calls.append(("deployment_ai", argv))
        return 0

    def env_ai(argv=None, **_kwargs):
        later_calls.append(("env_ai", argv))
        return 0

    def chroma(argv=None, **_kwargs):
        later_calls.append(("chroma", argv))
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert (
        main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=chroma,
        )
        == 2
    )
    assert later_calls == []


def test_migrate_stops_when_deployment_ai_fails_skips_env_ai_and_chroma(
    monkeypatch,
) -> None:
    later_calls: list[object] = []

    def sqlite(argv=None, **_kwargs):
        del argv
        return 0

    def jira(argv=None, **_kwargs):
        del argv
        return 0

    def deployment_ai(argv=None, **_kwargs):
        del argv
        return 2

    def env_ai(argv=None, **_kwargs):
        later_calls.append(("env_ai", argv))
        return 0

    def chroma(argv=None, **_kwargs):
        later_calls.append(("chroma", argv))
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert (
        main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=chroma,
        )
        == 2
    )
    assert later_calls == []


def test_migrate_stops_when_env_ai_fails_skips_chroma(monkeypatch) -> None:
    chroma_calls: list[object] = []

    def sqlite(argv=None, **_kwargs):
        del argv
        return 0

    def jira(argv=None, **_kwargs):
        del argv
        return 0

    def deployment_ai(argv=None, **_kwargs):
        del argv
        return 0

    def env_ai(argv=None, **_kwargs):
        del argv
        return 2

    def chroma(argv=None, **_kwargs):
        chroma_calls.append(argv)
        return 0

    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    assert (
        main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=chroma,
        )
        == 2
    )
    assert chroma_calls == []


def test_migrate_requires_workspace_id_for_chroma() -> None:
    def sqlite(argv=None, **_kwargs):
        del argv
        return 0

    def jira(argv=None, **_kwargs):
        del argv
        return 0

    def deployment_ai(argv=None, **_kwargs):
        del argv
        return 0

    def env_ai(argv=None, **_kwargs):
        del argv
        return 0

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main(
            [],
            run_sqlite=sqlite,
            run_jira_workspace=jira,
            run_deployment_ai=deployment_ai,
            run_env_ai=env_ai,
            run_chroma=lambda *a, **k: 0,
            getenv=lambda _key: None,
        )
    assert code == 2
    assert "DOCUMENT_CATALOG_WORKSPACE_ID" in stderr.getvalue()
