"""Per-invocation Xray file-tool binding resolved from MCP caller (#569)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrastructure.config import Settings


@dataclass(frozen=True, slots=True)
class _LazyXrayFileCreateBinding:
    """Binding whose destination collaborators resolve from the MCP caller."""

    _settings: Settings

    @property
    def importer(self):
        from composition.xray_export.mcp import _CallerBoundXrayImporter

        return _CallerBoundXrayImporter(self._settings)

    @property
    def lookup(self):
        return self.importer

    @property
    def updater(self):
        return self.importer

    @property
    def tags(self):
        from composition.xray_export.test_file_preview import build_test_file_tags

        return build_test_file_tags(self._settings)

    @property
    def project_key(self) -> str:
        return self._settings.xray.project_key or ""

    @property
    def destination_label(self) -> str:
        from composition.mcp.access import MissingCallerContextError, current_caller
        from composition.xray_export.destination import authorize_xray_destination
        from composition.xray_export.test_file_create import xray_destination_label

        key = self.project_key or "project"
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

    @property
    def story_issue_types(self):
        return frozenset(self._settings.xray.story_issue_types)

    @property
    def link_type(self) -> str:
        return self._settings.xray.link_type

    @property
    def link_direction(self) -> str:
        return self._settings.xray.link_direction

    @property
    def default_component(self) -> str | None:
        return self._settings.xray.default_component

    @property
    def new_file_name_template(self) -> str:
        return self._settings.xray.new_file_name_template

    @property
    def args_schema(self):
        from composition.xray_export.test_file_create import CreateXrayTestsFromFilesArgs

        return CreateXrayTestsFromFilesArgs

    @property
    def output_schema(self):
        from composition.xray_export.test_file_create import CreateXrayTestsFromFilesResult

        return CreateXrayTestsFromFilesResult

    @property
    def target_args_schema(self):
        from composition.xray_export.test_file_create import XrayTargetArgs

        return XrayTargetArgs

    @property
    def target_output_schema(self):
        from composition.xray_export.test_file_create import XrayTargetResult

        return XrayTargetResult

    @property
    def update_args_schema(self):
        from composition.xray_export.test_file_create import UpdateXrayTestsFromFilesArgs

        return UpdateXrayTestsFromFilesArgs

    @property
    def update_output_schema(self):
        from composition.xray_export.test_file_create import UpdateXrayTestsFromFilesResult

        return UpdateXrayTestsFromFilesResult

    @property
    def pull_args_schema(self):
        from composition.xray_export.test_file_pull import PullXrayTestsToFilesArgs

        return PullXrayTestsToFilesArgs

    @property
    def pull_output_schema(self):
        from composition.xray_export.test_file_pull import PullXrayTestsToFilesResult

        return PullXrayTestsToFilesResult


def build_caller_xray_file_create_binding(
    settings: Settings,
) -> _LazyXrayFileCreateBinding | None:
    """Return a caller-bound proxy when process Xray knobs are configured."""
    if not settings.xray.configured or settings.xray.project_key is None:
        return None
    return _LazyXrayFileCreateBinding(settings)
