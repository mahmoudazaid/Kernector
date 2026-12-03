"""Eligible-workspace derivation and project ACL filtering for #497."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from application.retrieve_knowledge import ProjectIdsForSource
from domain.auth.models import WorkspaceMembership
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
) -> tuple[EligibleWorkspace, ...]:
    """Return active memberships with a non-empty readable project set.

    Workspaces with empty ``readable_projects`` are omitted so callers never
    open a vector store for them. Client-supplied workspace lists are ignored;
    eligibility always comes from live membership + project-read policy.
    """
    eligible: list[EligibleWorkspace] = []
    for membership in memberships.list_memberships(principal.user_id):
        if membership.status != "active":
            continue
        policy = policy_for_workspace(membership.workspace_id)
        caller = ProjectAccessCaller(
            principal=principal, workspace_id=membership.workspace_id
        )
        readable = frozenset(policy.readable_projects(caller))
        if not readable:
            continue
        eligible.append(
            EligibleWorkspace(
                workspace_id=membership.workspace_id,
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
