"""Eligibility and project ACL filtering for cross-workspace search (#497)."""

from __future__ import annotations

from dataclasses import dataclass

from application.cross_workspace.eligibility import (
    EligibleWorkspace,
    filter_hits_by_readable_projects,
    list_eligible_workspaces,
)
from domain.auth.models import WorkspaceMembership
from domain.auth.principal import Principal
from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata, SourceReference
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy


class _MemMemberships:
    def __init__(self, rows: list[WorkspaceMembership]) -> None:
        self.rows = rows
        self.list_calls = 0

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        self.list_calls += 1
        return tuple(row for row in self.rows if row.principal_id == principal_id)


@dataclass(frozen=True, slots=True)
class _FixedPolicy:
    readable: tuple[str, ...]

    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        del caller
        return project_id in self.readable

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        del caller
        return self.readable


class _TrackingStore:
    """Records whether a store open was attempted."""

    def __init__(self) -> None:
        self.opened_for: list[str] = []

    def open(self, workspace_id: str) -> None:
        self.opened_for.append(workspace_id)


def _hit(source_id: str, *, project: str | None = None) -> ScoredChunk:
    ref = SourceReference(source_type="doc", source_id=source_id)
    return ScoredChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(ref, title=source_id),
            index=0,
            content=source_id,
        ),
        score=1.0,
    )


def test_list_eligible_skips_empty_readable_before_store_open() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_empty",
                role="member",
                status="active",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_ok",
                role="member",
                status="active",
            ),
        ]
    )
    store = _TrackingStore()
    policies = {
        "ws_empty": _FixedPolicy(()),
        "ws_ok": _FixedPolicy(("prj_one",)),
    }

    def policy_for(workspace_id: str) -> ProjectAccessPolicy:
        # Eligibility must decide before any store open.
        assert workspace_id not in store.opened_for
        return policies[workspace_id]

    eligible = list_eligible_workspaces(
        memberships=memberships,
        principal=principal,
        policy_for_workspace=policy_for,
    )
    assert eligible == (
        EligibleWorkspace(
            workspace_id="ws_ok", readable_projects=frozenset({"prj_one"})
        ),
    )
    # Callers open stores only for returned workspaces.
    for item in eligible:
        store.open(item.workspace_id)
    assert store.opened_for == ["ws_ok"]


def test_list_eligible_ignores_client_workspace_list() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_mine",
                role="member",
                status="active",
            ),
        ]
    )
    client_claimed = ("ws_mine", "ws_other", "ws_evil")

    def policy_for(workspace_id: str) -> ProjectAccessPolicy:
        assert workspace_id == "ws_mine"
        assert workspace_id in client_claimed  # client may claim anything
        return _FixedPolicy(("prj_one",))

    eligible = list_eligible_workspaces(
        memberships=memberships,
        principal=principal,
        policy_for_workspace=policy_for,
    )
    assert [item.workspace_id for item in eligible] == ["ws_mine"]


def test_list_eligible_skips_inactive_memberships() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_disabled",
                role="member",
                status="disabled",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_revoked",
                role="member",
                status="revoked",
            ),
        ]
    )
    eligible = list_eligible_workspaces(
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda _ws: _FixedPolicy(("prj_one",)),
    )
    assert eligible == ()


def test_list_eligible_admin_includes_non_member_active_workspaces() -> None:
    """Active System Admin eligibility is registry+policy, not membership-only (#509)."""
    principal = Principal(user_id="usr_admin", username="admin")
    memberships = _MemMemberships([])
    policies = {
        "ws_foreign": _FixedPolicy(("prj_a",)),
        "ws_empty": _FixedPolicy(()),
    }

    eligible = list_eligible_workspaces(
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda ws: policies[ws],
        membership_independent=True,
        active_workspace_ids=("ws_foreign", "ws_empty"),
    )
    assert eligible == (
        EligibleWorkspace(
            workspace_id="ws_foreign", readable_projects=frozenset({"prj_a"})
        ),
    )


def test_list_eligible_admin_still_ignores_client_supplied_extra_ids() -> None:
    """membership_independent uses only the trusted active-workspace list (#509)."""
    principal = Principal(user_id="usr_admin", username="admin")
    memberships = _MemMemberships([])
    client_claimed = ("ws_trusted", "ws_evil")

    eligible = list_eligible_workspaces(
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda ws: _FixedPolicy(("prj_one",)),
        membership_independent=True,
        active_workspace_ids=("ws_trusted",),
    )
    assert [item.workspace_id for item in eligible] == ["ws_trusted"]
    assert "ws_evil" in client_claimed
    assert "ws_evil" not in {item.workspace_id for item in eligible}


def test_filter_drops_same_workspace_other_project_across_channels() -> None:
    """Membership + access to project A must not expose project B."""
    readable = frozenset({"prj_a"})
    project_map = {
        "doc_a": ("prj_a",),
        "doc_b": ("prj_b",),
        "doc_none": (),
    }

    def project_ids_for(ref: SourceReference) -> tuple[str, ...]:
        return project_map.get(ref.source_id, ())

    for channel_hits in (
        (_hit("doc_a"), _hit("doc_b")),  # exact-like
        (_hit("doc_b"), _hit("doc_a")),  # vector-like
        (_hit("doc_none"), _hit("doc_b"), _hit("doc_a")),  # lexical-like
    ):
        filtered = filter_hits_by_readable_projects(
            channel_hits,
            readable_projects=readable,
            project_ids_for=project_ids_for,
        )
        assert [hit.chunk.reference.source_id for hit in filtered] == ["doc_a"]
