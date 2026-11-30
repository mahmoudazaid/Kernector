"""Composition facade for MCP settings and registry wiring."""

from __future__ import annotations

from collections.abc import Callable

from application.retrieve_knowledge import RetrieveKnowledge
from composition.mcp.wiring import build_mcp_tool_registry
from composition.mcp.tool_registry import McpToolRegistry
from domain.ports import ChatModel, VectorStore
from infrastructure.config import McpSettings, Settings, require_mcp_settings_from_env


def load_mcp_settings() -> McpSettings:
    """Load fail-closed MCP settings for the presentation adapter."""
    return require_mcp_settings_from_env()


def build_mcp_registry_for_runtime(
    settings: Settings,
    *,
    retrieve: RetrieveKnowledge | None = None,
    chat_model_factory: Callable[[], ChatModel] | None = None,
) -> McpToolRegistry:
    """Wire the MCP registry from runtime settings (lazy ChatModel + retrieve).

    Retrieve/Chroma is deferred until ``core.search_knowledge`` is invoked so
    Admin catalog listing does not contend with a second PersistentClient.
    When *retrieve* is omitted, MCP stays process-bound until every registered
    tool is caller-workspace aware.

    The vector store (and hybrid BM25 hydrate) is built once and reused. Each
    search still builds a fresh ``WorkspaceAiRuntime`` so credential
    revoke/rotate and embedding-profile fingerprint changes apply without a
    process restart (#464) — without reopening Chroma or re-scanning the
    collection on every call.
    """
    from composition.container import (
        _require_workspace_id,
        build_retrieve_knowledge,
        build_vector_store,
    )
    from composition.providers.runtime import build_workspace_ai_runtime

    fixed_retrieve = retrieve
    workspace_id = _require_workspace_id(settings)
    cached_store: VectorStore | None = None

    def _shared_store() -> VectorStore:
        nonlocal cached_store
        if cached_store is None:
            cached_store = build_vector_store(settings, workspace_id=workspace_id)
        return cached_store

    def _lazy_retrieve() -> RetrieveKnowledge:
        if fixed_retrieve is not None:
            return fixed_retrieve
        return build_retrieve_knowledge(
            settings,
            vector_store=_shared_store(),
            workspace_id=workspace_id,
            ai_runtime=build_workspace_ai_runtime(
                settings, workspace_id=workspace_id
            ),
        )

    def _factory() -> ChatModel:
        if chat_model_factory is not None:
            return chat_model_factory()
        return build_workspace_ai_runtime(
            settings, workspace_id=workspace_id
        ).chat_model()

    return build_mcp_tool_registry(
        settings,
        retrieve=_lazy_retrieve,
        chat_model_factory=_factory,
    )


__all__ = (
    "McpSettings",
    "build_mcp_registry_for_runtime",
    "load_mcp_settings",
)
