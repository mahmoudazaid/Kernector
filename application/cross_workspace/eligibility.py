"""Eligible-workspace derivation and project ACL filtering for #497."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from application.retrieve_knowledge import ProjectIdsForSource
from domain.auth.ports import MembershipStore
from domain.auth.principal import Principal
from domain.knowledge import ScoredChunk
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy

PolicyFactory = Callable[[str], ProjectAccessPolicy]


@dataclass(frozen=True, slots=True)
class EligibleWorkspace:
    """One workspace the principal may search, with readable project ids."""

    workspace_id: str
    readable_projects: frozenset[str]


def list_eligible_workspaces(
    *,
    memberships: MembershipStore,
    principal: Principal,
    policy_for_workspace: PolicyFactory,
    membership_independent: bool = False,
    active_workspace_ids: Sequence[str] | None = None,
) -> tuple[EligibleWorkspace, ...]:
    """Return workspaces with a non-empty readable project set.

    Workspaces with empty ``readable_projects`` are omitted so callers never
    open a vector store for them. Client-supplied workspace lists are ignored;
    eligibility always comes from live membership + project-read policy, or —
    for active System Admin — from the trusted active workspace directory
    plus the same project-read policy (#509).
    """
    if membership_independent:
        candidates = tuple(active_workspace_ids or ())
    else:
        candidates = tuple(
            membership.workspace_id
            for membership in memberships.list_memberships(principal.user_id)
            if membership.status == "active"
        )
    eligible: list[EligibleWorkspace] = []
    for workspace_id in candidates:
        policy = policy_for_workspace(workspace_id)
        caller = ProjectAccessCaller(
            principal=principal, workspace_id=workspace_id
        )
        readable = frozenset(policy.readable_projects(caller))
        if not readable:
            continue
        eligible.append(
            EligibleWorkspace(
                workspace_id=workspace_id,
                readable_projects=readable,
            )
        )
    return tuple(eligible)


def filter_hits_by_readable_projects(
    hits: Sequence[ScoredChunk],
    *,
    readable_projects: frozenset[str],
    project_ids_for: ProjectIdsForSource,
) -> tuple[ScoredChunk, ...]:
    """Keep hits whose source belongs to at least one readable project.

    Hits with no project association are dropped (same isolation posture as
    project-scoped single-workspace filtering).
    """
    kept: list[ScoredChunk] = []
    for hit in hits:
        projects = project_ids_for(hit.chunk.reference)
        if not projects:
            continue
        if readable_projects.isdisjoint(projects):
            continue
        kept.append(hit)
    return tuple(kept)
