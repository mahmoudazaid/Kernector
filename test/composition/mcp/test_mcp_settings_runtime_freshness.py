"""MCP chat/retrieve rebuild workspace AI runtime per invocation (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field

from application.contracts import RetrieveRequest, RetrieveResponse
from composition.mcp import settings as mcp_settings
from composition.mcp.search_knowledge import TOOL_NAME, SearchKnowledgeTool
from composition.mcp.tool_registry import McpToolContribution, McpToolRegistry
from composition.mcp.wiring import build_mcp_tool_registry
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


@dataclass
class _LabeledRetrieve:
    label: str

    def execute(self, request: RetrieveRequest) -> RetrieveResponse:
        del request
        return RetrieveResponse(hits=())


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


def test_mcp_search_rebuilds_runtime_through_contribution_cache(
    monkeypatch, tmp_path
) -> None:
    """Fresh runtime even when ``McpToolContribution.get()`` caches the tool.

    The vector store must stay process-cached (one Chroma/BM25 hydrate) while
    the AI runtime is rebuilt per search.
    """
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    settings = load_settings()
    built: list[str] = []
    store_builds: list[object] = []
    shared_store = object()

    def _runtime(_settings, *, workspace_id: str):
        label = f"rt-{len(built)}"
        built.append(label)
        return _CountingRuntime(label)

    def _retrieve(_settings, **kwargs):
        assert kwargs["vector_store"] is shared_store
        runtime = kwargs["ai_runtime"]
        return _LabeledRetrieve(runtime.label)

    def _store(_settings, **_kwargs):
        store_builds.append(object())
        return shared_store

    monkeypatch.setattr(
        "composition.providers.runtime.build_workspace_ai_runtime",
        _runtime,
    )
    monkeypatch.setattr("composition.container.build_vector_store", _store)
    monkeypatch.setattr(
        "composition.container.build_retrieve_knowledge",
        _retrieve,
    )

    registry = mcp_settings.build_mcp_registry_for_runtime(settings)
    contribution = registry._by_id[TOOL_NAME]
    first_tool = contribution.get()
    second_tool = contribution.get()
    assert first_tool is second_tool

    first_tool.run({"query": "alpha"})
    first_tool.run({"query": "beta"})

    assert built == ["rt-0", "rt-1"]
    assert len(store_builds) == 1


def test_search_knowledge_tool_resolves_factory_per_run() -> None:
    calls: list[str] = []

    def _factory() -> _LabeledRetrieve:
        label = f"r-{len(calls)}"
        calls.append(label)
        return _LabeledRetrieve(label)

    tool = SearchKnowledgeTool(_factory)
    tool.run({"query": "one"})
    tool.run({"query": "two"})
    assert calls == ["r-0", "r-1"]


def test_build_mcp_tool_registry_passes_lazy_retrieve_to_search(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    settings = load_settings()
    calls: list[int] = []

    def _lazy() -> _LabeledRetrieve:
        calls.append(len(calls))
        return _LabeledRetrieve(f"r-{calls[-1]}")

    registry = build_mcp_tool_registry(settings, retrieve=_lazy)
    tool = registry._by_id[TOOL_NAME].get()
    assert isinstance(tool, SearchKnowledgeTool)
    tool.run({"query": "a"})
    tool.run({"query": "b"})
    assert calls == [0, 1]
