"""Composition facade for MCP settings and registry wiring."""

from __future__ import annotations

from collections.abc import Callable

from application.retrieve_knowledge import RetrieveKnowledge
from composition.mcp.wiring import build_mcp_tool_registry
from composition.mcp.tool_registry import McpToolRegistry
from domain.ports import ChatModel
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
    """
    from composition.container import (
        build_chat_model,
        build_retrieve_knowledge,
        build_vector_store,
    )
    fixed_retrieve = retrieve
    cached_retrieve: RetrieveKnowledge | None = None

    def _lazy_retrieve() -> RetrieveKnowledge:
        nonlocal cached_retrieve
        if fixed_retrieve is not None:
            return fixed_retrieve
        if cached_retrieve is None:
            store = build_vector_store(settings)
            cached_retrieve = build_retrieve_knowledge(
                settings,
                vector_store=store,
            )
        return cached_retrieve

    def _factory() -> ChatModel:
        if chat_model_factory is not None:
            return chat_model_factory()
        # MCP remains process-bound to DOCUMENT_CATALOG_WORKSPACE_ID (ADR 0015).
        bound = getattr(settings.document_catalog, "workspace_id", None)
        if bound:
            from composition.providers.chat import resolve_chat_model_for_workspace

            return resolve_chat_model_for_workspace(
                settings, workspace_id=str(bound)
            )
        return build_chat_model(settings)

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
