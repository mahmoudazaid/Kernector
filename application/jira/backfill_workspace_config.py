"""One-shot env → Hub per-workspace Jira configuration backfill (#567)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from domain.jira.workspace_config import JiraEdition, WorkspaceJiraConfig

__all__ = [
    "BackfillWorkspaceJiraConfigFromEnv",
    "BackfillWorkspaceJiraConfigResult",
    "JiraEnvBackfillInput",
    "WorkspaceJiraBackfillStore",
]


@dataclass(frozen=True, slots=True)
class JiraEnvBackfillInput:
    """Env-derived seed inputs for the Hub Jira oneshot (never log secrets)."""

    edition: JiraEdition | None
    base_url: str | None
    allow_http: bool
    extra_workspace_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BackfillWorkspaceJiraConfigResult:
    """Outcome of one oneshot attempt."""

    already_completed: bool
    workspaces_seeded: int
    workspaces_skipped_existing: int = 0


class WorkspaceJiraBackfillStore(Protocol):
    """Catalog port for discover / skip-existing / atomic seed + marker."""

    def is_backfill_completed(self) -> bool: ...

    def discover_workspace_ids(self) -> frozenset[str]: ...

    def get(self, workspace_id: str) -> WorkspaceJiraConfig | None: ...

    def seed_configs_and_mark_completed(
        self, configs: tuple[WorkspaceJiraConfig, ...]
    ) -> None: ...


def _build_seed_config(
    workspace_id: str,
    source: JiraEnvBackfillInput,
) -> WorkspaceJiraConfig:
    if source.edition is None:
        raise ValueError("cannot build a seed config without an edition")
    if source.edition == "cloud":
        return WorkspaceJiraConfig(
            workspace_id=workspace_id,
            edition="cloud",
            base_url=None,
            url_provenance=None,
            version=0,
        )
    if source.base_url is None or not str(source.base_url).strip():
        raise ValueError("data_center backfill requires base_url")
    raw = str(source.base_url).strip().rstrip("/")
    if raw.lower().startswith("http://"):
        if not source.allow_http:
            raise ValueError(
                "http base_url requires allow_http for legacy grandfather backfill"
            )
        provenance: Literal["env_backfill", "legacy_http_grandfathered"] = (
            "legacy_http_grandfathered"
        )
    else:
        provenance = "env_backfill"
    return WorkspaceJiraConfig(
        workspace_id=workspace_id,
        edition="data_center",
        base_url=raw,
        url_provenance=provenance,
        version=0,
    )


class BackfillWorkspaceJiraConfigFromEnv:
    """Seed existing workspaces from legacy env exactly once; never overwrite."""

    def __init__(self, *, store: WorkspaceJiraBackfillStore) -> None:
        self._store = store

    def execute(self, source: JiraEnvBackfillInput) -> BackfillWorkspaceJiraConfigResult:
        if self._store.is_backfill_completed():
            return BackfillWorkspaceJiraConfigResult(
                already_completed=True,
                workspaces_seeded=0,
                workspaces_skipped_existing=0,
            )

        workspace_ids = set(self._store.discover_workspace_ids())
        for extra in source.extra_workspace_ids:
            stripped = str(extra).strip()
            if stripped:
                workspace_ids.add(stripped)

        if source.edition is None:
            self._store.seed_configs_and_mark_completed(())
            return BackfillWorkspaceJiraConfigResult(
                already_completed=False,
                workspaces_seeded=0,
                workspaces_skipped_existing=0,
            )

        # Validate URL shape once before touching the store so partial failure
        # cannot leave a completed marker after a bad env.
        if source.edition == "data_center":
            _build_seed_config("__validate__", source)

        to_seed: list[WorkspaceJiraConfig] = []
        skipped = 0
        for workspace_id in sorted(workspace_ids):
            if self._store.get(workspace_id) is not None:
                skipped += 1
                continue
            to_seed.append(_build_seed_config(workspace_id, source))

        self._store.seed_configs_and_mark_completed(tuple(to_seed))
        return BackfillWorkspaceJiraConfigResult(
            already_completed=False,
            workspaces_seeded=len(to_seed),
            workspaces_skipped_existing=skipped,
        )
