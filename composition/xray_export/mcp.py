"""MCP schemas and per-invocation workspace binding for Xray (#569)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from domain.ports import XrayTestImporter
    from infrastructure.config import Settings


class CreateXrayTestsArgs(BaseModel):
    """Arguments for ``software_delivery.create_xray_tests`` on MCP."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(
        min_length=1,
        max_length=128,
        description=(
            "Test Design draft id whose selected, generated cases become Xray tests."
        ),
    )
    link_source_issue: bool = Field(
        default=True,
        description=(
            "Link each created test to the draft's Jira issue when possible."
        ),
    )


class CreateXrayTestsResult(BaseModel):
    """Safe receipt: created issue keys and counts only."""

    model_config = ConfigDict(extra="forbid")

    created_keys: list[str]
    created_count: int
    failed_count: int


class _CallerBoundXrayImporter:
    """Proxy that resolves the workspace importer on every destination call.

    Missing Hub grants and Jira reauthorization failures are mapped to
    ``ToolSourceNotConnectedError`` so MCP reports ``source_not_connected``
    (#769). Chat keeps the application errors for HTTP 409 mapping.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _importer(self):
        from composition.container import _xray_tool_collaborators
        from composition.mcp.access import MissingCallerContextError, current_caller

        caller = current_caller()
        if caller is None:
            raise MissingCallerContextError(
                "Authenticated MCP caller context is required for Xray tools."
            )
        importer, _load = _xray_tool_collaborators(
            self._settings, workspace_id=caller.workspace_id
        )
        if importer is None:
            raise MissingCallerContextError(
                "Xray is not available for the caller's workspace."
            )
        return importer

    def __getattr__(self, name: str) -> Any:
        # Forward XrayTestImporter / XrayIssueLookup / XrayTestUpdater ports.
        # Lookup of ``schema`` on the lazy importer calls ``_client()`` immediately.
        attr = _map_xray_source_errors(lambda: getattr(self._importer(), name))
        if not callable(attr):
            return attr

        def _mapped(*args: object, **kwargs: object) -> Any:
            return _map_xray_source_errors(lambda: attr(*args, **kwargs))

        return _mapped


def _map_xray_source_errors(call: Callable[[], Any]) -> Any:
    """Map disconnected or reauth-required Xray sources to the MCP tool code."""
    from application.errors import (
        JiraReauthorizationRequiredError,
        SourceNotConnectedError,
        SourceReauthorizationRequiredError,
    )
    from domain.errors import ToolSourceNotConnectedError

    try:
        return call()
    except (
        SourceNotConnectedError,
        SourceReauthorizationRequiredError,
        JiraReauthorizationRequiredError,
    ) as exc:
        raise ToolSourceNotConnectedError(
            ToolSourceNotConnectedError.__doc__ or type(exc).__name__
        ) from exc


@dataclass(frozen=True, slots=True)
class XrayMcpBinding:
    """Collaborators for the pack's ``build_mcp_tools(xray_binding=...)``."""

    importer: XrayTestImporter
    load_draft: Callable[[str], object]
    project_key: str
    on_created: Callable[[str, tuple[str, ...]], None] | None = None
    args_schema: type = field(default=CreateXrayTestsArgs)
    output_schema: type = field(default=CreateXrayTestsResult)
    _settings: Settings | None = None

    @property
    def destination_label(self) -> str:
        """Jira project and instance for the caller's authorized destination."""
        from composition.mcp.access import MissingCallerContextError, current_caller
        from composition.xray_export.destination import authorize_xray_destination
        from composition.xray_export.test_file_create import xray_destination_label

        key = self.project_key or "project"
        if self._settings is None:
            return f"Jira project {key}"
        caller = current_caller()
        if caller is None:
            raise MissingCallerContextError(
                "Authenticated MCP caller context is required for Xray tools."
            )
        try:
            dest = authorize_xray_destination(
                self._settings,
                workspace_id=caller.workspace_id,
                project_key=key,
                caller_project_keys=frozenset({key}),
            )
        except Exception:
            return xray_destination_label(self._settings, key)
        return xray_destination_label(
            self._settings, dest.project_key, site_url=dest.site_url
        )


def build_mcp_xray_binding(settings: Settings) -> XrayMcpBinding | None:
    """Return a binding that resolves workspace collaborators per invocation."""
    if not settings.xray.configured or settings.xray.project_key is None:
        return None
    from composition.container import _xray_receipt_recorder
    from composition.mcp.access import MissingCallerContextError, current_caller

    proxy = _CallerBoundXrayImporter(settings)

    def load_draft(draft_id: str):
        from composition.container import _xray_tool_collaborators

        caller = current_caller()
        if caller is None:
            raise MissingCallerContextError(
                "Authenticated MCP caller context is required for Xray tools."
            )
        _importer, loader = _xray_tool_collaborators(
            settings, workspace_id=caller.workspace_id
        )
        if loader is None:
            return None
        return loader(draft_id)

    def on_created(draft_id: str, created_keys: tuple[str, ...]) -> None:
        caller = current_caller()
        workspace_id = None if caller is None else caller.workspace_id
        recorder = _xray_receipt_recorder(settings, workspace_id=workspace_id)
        if recorder is not None:
            recorder(draft_id, created_keys)

    return XrayMcpBinding(
        importer=proxy,  # type: ignore[arg-type]
        load_draft=load_draft,
        project_key=settings.xray.project_key or "",
        _settings=settings,
        on_created=on_created,
    )
