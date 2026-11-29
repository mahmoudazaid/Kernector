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
    When *retrieve* is omitted, each invocation binds to the trusted MCP
    caller's ``workspace_id`` (#448).
    """
    from composition.container import (
        build_chat_model,
        build_retrieve_knowledge,
        build_vector_store,
    )
    from composition.mcp.access import current_caller

    fixed_retrieve = retrieve
    retrieve_by_workspace: dict[str, RetrieveKnowledge] = {}

    def _lazy_retrieve() -> RetrieveKnowledge:
        if fixed_retrieve is not None:
            return fixed_retrieve
        caller = current_caller()
        if caller is None:
            # Tests / admin paths without a bound caller: env workspace.
            if "" not in retrieve_by_workspace:
                retrieve_by_workspace[""] = build_retrieve_knowledge(settings)
            return retrieve_by_workspace[""]
        workspace_id = caller.workspace_id
        cached = retrieve_by_workspace.get(workspace_id)
        if cached is None:
            store = build_vector_store(settings, workspace_id=workspace_id)
            cached = build_retrieve_knowledge(settings, vector_store=store)
            retrieve_by_workspace[workspace_id] = cached
        return cached

    def _factory() -> ChatModel:
        if chat_model_factory is not None:
            return chat_model_factory()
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
