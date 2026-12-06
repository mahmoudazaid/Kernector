"""One-shot Hub Jira env → workspace config backfill (#567 seam 5)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.jira.backfill_workspace_config import (
    BackfillWorkspaceJiraConfigFromEnv,
    JiraEnvBackfillInput,
)
from application.jira.workspace_config import GetWorkspaceJiraConfig
from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.connectors.jira.sql_workspace_config import SqlWorkspaceJiraConfigStore


@dataclass
class FakeBackfillStore:
    """In-memory stand-in for the catalog backfill port."""

    workspaces: set[str] = field(default_factory=set)
    rows: dict[str, WorkspaceJiraConfig] = field(default_factory=dict)
    completed: bool = False
    fail_on_seed: bool = False
    seed_calls: int = 0

    def is_backfill_completed(self) -> bool:
        return self.completed

    def discover_workspace_ids(self) -> frozenset[str]:
        return frozenset(self.workspaces)

    def get(self, workspace_id: str) -> WorkspaceJiraConfig | None:
        return self.rows.get(workspace_id)

    def seed_configs_and_mark_completed(
        self, configs: tuple[WorkspaceJiraConfig, ...]
    ) -> None:
        self.seed_calls += 1
        if self.fail_on_seed:
            raise RuntimeError("simulated backfill failure")
        for config in configs:
            if config.workspace_id in self.rows:
                continue
            self.rows[config.workspace_id] = config
        self.completed = True


def _dc_source(
    *,
    base_url: str = "https://jira.example.com",
    allow_http: bool = False,
    extra: tuple[str, ...] = (),
) -> JiraEnvBackfillInput:
    return JiraEnvBackfillInput(
        edition="data_center",
        base_url=base_url,
        allow_http=allow_http,
        extra_workspace_ids=extra,
    )


def _cloud_source(*, extra: tuple[str, ...] = ()) -> JiraEnvBackfillInput:
    return JiraEnvBackfillInput(
        edition="cloud",
        base_url=None,
        allow_http=False,
        extra_workspace_ids=extra,
    )


def test_atomic_success_seeds_all_existing_workspaces_and_marks_complete() -> None:
    store = FakeBackfillStore(workspaces={"ws_a", "ws_b"})
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(_dc_source())

    assert result.already_completed is False
    assert result.workspaces_seeded == 2
    assert store.completed is True
    assert store.rows["ws_a"].edition == "data_center"
    assert store.rows["ws_a"].base_url == "https://jira.example.com"
    assert store.rows["ws_a"].url_provenance == "env_backfill"
    assert store.rows["ws_b"].url_provenance == "env_backfill"


def test_atomic_failure_leaves_marker_unset_and_no_partial_rows() -> None:
    store = FakeBackfillStore(workspaces={"ws_a", "ws_b"}, fail_on_seed=True)

    with pytest.raises(RuntimeError, match="simulated backfill failure"):
        BackfillWorkspaceJiraConfigFromEnv(store=store).execute(_dc_source())

    assert store.completed is False
    assert store.rows == {}


def test_idempotent_second_run_is_noop() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})
    use_case = BackfillWorkspaceJiraConfigFromEnv(store=store)
    first = use_case.execute(_dc_source())
    second = use_case.execute(_dc_source(base_url="https://other.example.com"))

    assert first.already_completed is False
    assert second.already_completed is True
    assert second.workspaces_seeded == 0
    assert store.seed_calls == 1
    assert store.rows["ws_a"].base_url == "https://jira.example.com"


def test_never_overwrites_existing_hub_admin_row() -> None:
    existing = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="cloud",
        base_url=None,
        url_provenance=None,
        version=0,
    )
    store = FakeBackfillStore(
        workspaces={"ws_a", "ws_b"},
        rows={"ws_a": existing},
    )
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(_dc_source())

    assert result.workspaces_seeded == 1
    assert result.workspaces_skipped_existing == 1
    assert store.rows["ws_a"] is existing
    assert store.rows["ws_b"].edition == "data_center"
    assert store.completed is True


def test_new_workspaces_after_marker_remain_unconfigured() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})
    use_case = BackfillWorkspaceJiraConfigFromEnv(store=store)
    use_case.execute(_dc_source())

    store.workspaces.add("ws_new")
    again = use_case.execute(_dc_source())

    assert again.already_completed is True
    assert "ws_new" not in store.rows
    assert store.get("ws_new") is None


def test_grandfather_http_only_when_allow_http_was_effective() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(
        _dc_source(base_url="http://jira.internal", allow_http=True)
    )

    assert result.workspaces_seeded == 1
    seeded = store.rows["ws_a"]
    assert seeded.base_url == "http://jira.internal"
    assert seeded.url_provenance == "legacy_http_grandfathered"


def test_http_without_allow_http_is_rejected() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})

    with pytest.raises(ValueError, match="allow_http|http"):
        BackfillWorkspaceJiraConfigFromEnv(store=store).execute(
            _dc_source(base_url="http://jira.internal", allow_http=False)
        )

    assert store.completed is False
    assert store.rows == {}


def test_cloud_env_seeds_cloud_edition_without_url() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(_cloud_source())

    assert result.workspaces_seeded == 1
    assert store.rows["ws_a"].edition == "cloud"
    assert store.rows["ws_a"].base_url is None
    assert store.rows["ws_a"].url_provenance is None


def test_no_env_source_still_marks_completed_without_seeds() -> None:
    store = FakeBackfillStore(workspaces={"ws_a"})
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(
        JiraEnvBackfillInput(
            edition=None,
            base_url=None,
            allow_http=False,
            extra_workspace_ids=(),
        )
    )

    assert result.already_completed is False
    assert result.workspaces_seeded == 0
    assert store.completed is True
    assert store.rows == {}


def test_extra_workspace_ids_are_included() -> None:
    store = FakeBackfillStore(workspaces=set())
    result = BackfillWorkspaceJiraConfigFromEnv(store=store).execute(
        _cloud_source(extra=("catalog_owner",))
    )

    assert result.workspaces_seeded == 1
    assert "catalog_owner" in store.rows


def test_get_still_does_not_write_after_backfill_api_exists(tmp_path) -> None:
    """Regression: configuration GET must not create rows (seam 4 + 5)."""
    path = tmp_path / "catalog.sqlite"
    store = SqlWorkspaceJiraConfigStore(path)
    GetWorkspaceJiraConfig(config_store=store).execute(
        "ws_absent", include_sensitive=False
    )
    assert store.get("ws_absent") is None
