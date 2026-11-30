"""MCP chat/retrieve factories rebuild workspace AI runtime per invocation (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field

from composition.mcp import settings as mcp_settings
from composition.mcp.tool_registry import McpToolRegistry
from infrastructure.config import load_settings


@dataclass
class _CountingChat:
    label: str


@dataclass
class _CountingRuntime:
    label: str
    chat_calls: list[str] = field(default_factory=list)

    def chat_model(self) -> _CountingChat:
        self.chat_calls.append(self.label)
        return _CountingChat(self.label)


def test_mcp_chat_factory_builds_fresh_runtime_each_call(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    settings = load_settings()
    built: list[str] = []
    captured: dict[str, object] = {}

    def _runtime(_settings, *, workspace_id: str):
        assert workspace_id == "test-workspace"
        label = f"rt-{len(built)}"
        built.append(label)
        return _CountingRuntime(label)

    def _capture_registry(_settings, *, retrieve, chat_model_factory):
        captured["factory"] = chat_model_factory
        captured["retrieve"] = retrieve
        return McpToolRegistry(contributions=(), enabled_packs=())

    monkeypatch.setattr(
        "composition.providers.runtime.build_workspace_ai_runtime",
        _runtime,
    )
    monkeypatch.setattr(mcp_settings, "build_mcp_tool_registry", _capture_registry)

    mcp_settings.build_mcp_registry_for_runtime(settings)
    factory = captured["factory"]
    assert callable(factory)
    first = factory()
    second = factory()

    assert first.label == "rt-0"
    assert second.label == "rt-1"
    assert built == ["rt-0", "rt-1"]


def test_mcp_retrieve_factory_builds_fresh_runtime_each_call(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    settings = load_settings()
    built: list[str] = []
    captured: dict[str, object] = {}

    class _StubRetrieve:
        def __init__(self, label: str) -> None:
            self.label = label

    def _runtime(_settings, *, workspace_id: str):
        label = f"rt-{len(built)}"
        built.append(label)
        return _CountingRuntime(label)

    def _retrieve(_settings, **kwargs):
        runtime = kwargs["ai_runtime"]
        return _StubRetrieve(runtime.label)

    def _store(_settings, **_kwargs):
        return object()

    def _capture_registry(_settings, *, retrieve, chat_model_factory):
        captured["retrieve"] = retrieve
        return McpToolRegistry(contributions=(), enabled_packs=())

    monkeypatch.setattr(
        "composition.providers.runtime.build_workspace_ai_runtime",
        _runtime,
    )
    monkeypatch.setattr(
        "composition.container.build_vector_store",
        _store,
    )
    monkeypatch.setattr(
        "composition.container.build_retrieve_knowledge",
        _retrieve,
    )
    monkeypatch.setattr(mcp_settings, "build_mcp_tool_registry", _capture_registry)

    mcp_settings.build_mcp_registry_for_runtime(settings)
    lazy = captured["retrieve"]
    assert callable(lazy)
    first = lazy()
    second = lazy()

    assert first.label == "rt-0"
    assert second.label == "rt-1"
    assert built == ["rt-0", "rt-1"]
