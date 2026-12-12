"""Trusted workspace selection and ProjectAccessCaller resolution (#447, #509).

HTTP product requests derive the active workspace from the authenticated
principal and active memberships. ``DOCUMENT_CATALOG_WORKSPACE_ID`` is only an
explicit single-operator bootstrap constraint — never an implicit default and
never a substitute for membership verification.

Active System Admin may select/resolve an existing **active** registry
workspace without membership when ``membership_independent=True`` (set only
from ``is_active_system_admin``). That flag never invents a default workspace.
"""

from __future__ import annotations

from domain.auth.ports import MembershipStore
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.config import Settings


class NoActiveMembershipError(Exception):
    """Principal has no active membership for the trusted workspace."""


class TrustedWorkspaceSelectionRequiredError(Exception):
    """Multiple active memberships and no validated session selection."""


def _active_registry_workspace(
    memberships: MembershipStore, workspace_id: str
) -> bool:
    """Return whether *workspace_id* exists in the registry and is active."""
    get_workspace = getattr(memberships, "get_workspace", None)
    if get_workspace is None:
        return False
    record = get_workspace(workspace_id)
    return record is not None and record.lifecycle == "active"


def resolve_trusted_project_access_caller(
    principal: Principal,
    workspace_id: str,
    memberships: MembershipStore,
    *,
    membership_independent: bool = False,
) -> ProjectAccessCaller:
    """Return a caller after verifying active membership or admin registry access.

    Args:
        principal: Authenticated principal (never from request body).
        workspace_id: Already-trusted server-selected workspace id.
        memberships: Membership store for verification (and optional registry).
        membership_independent: When True (active System Admin only), allow an
            existing active registry workspace without membership.

    Returns:
        ProjectAccessCaller bound to *principal* and *workspace_id*.

    Raises:
        NoActiveMembershipError: No active membership / registry eligibility.
    """
    if membership_independent and _active_registry_workspace(
        memberships, workspace_id
    ):
        return ProjectAccessCaller(
            principal=principal, workspace_id=workspace_id
        )

    membership = memberships.get_membership(principal.user_id, workspace_id)
    if membership is None or membership.status != "active":
        raise NoActiveMembershipError(
            "active workspace membership is required"
        )
    return ProjectAccessCaller(principal=principal, workspace_id=workspace_id)


def select_trusted_workspace(
    principal: Principal,
    memberships: MembershipStore,
    *,
    session_selected_workspace_id: str | None = None,
    bootstrap_workspace_id: str | None = None,
    preferred_workspace_id: str | None = None,
    membership_independent: bool = False,
) -> str:
    """Select the trusted workspace for *principal*.

    Rules:
        - Bootstrap mode: constrain to ``bootstrap_workspace_id``; still
          require an active membership in that workspace unless
          ``membership_independent`` and the id is an active registry row.
        - Active System Admin (``membership_independent``): may use validated
          session/preferred/bootstrap targets that exist and are **active** in
          the registry without membership. Never invent a default when none
          of those targets are usable. With memberships, explicit active
          registry targets still win (admin may enter WS B while member of A).
        - Non-admin: zero active memberships deny; one auto-select; multiple
          prefer validated session then preferred membership.
        - Product HTTP still passes the env catalog id as preferred until the
          web workspace picker ships.

    Args:
        principal: Authenticated principal.
        memberships: Membership store.
        session_selected_workspace_id: Server-side session selection when set.
        bootstrap_workspace_id: Explicit single-operator bootstrap workspace.
        preferred_workspace_id: Optional preferred workspace among actives.
        membership_independent: Active System Admin registry bypass flag.

    Returns:
        Trusted workspace id.

    Raises:
        NoActiveMembershipError: Zero usable memberships or invalid selection.
        TrustedWorkspaceSelectionRequiredError: Multiple memberships without
            a validated session selection or usable preferred workspace; or
            System Admin with zero memberships and no explicit target.
    """
    if bootstrap_workspace_id is not None:
        if membership_independent and _active_registry_workspace(
            memberships, bootstrap_workspace_id
        ):
            return bootstrap_workspace_id
        active_for_bootstrap = tuple(
            row
            for row in memberships.list_memberships(principal.user_id)
            if row.status == "active"
        )
        for row in active_for_bootstrap:
            if row.workspace_id == bootstrap_workspace_id:
                return bootstrap_workspace_id
        raise NoActiveMembershipError(
            "active membership required for bootstrap workspace"
        )

    if membership_independent:
        if session_selected_workspace_id is not None:
            if _active_registry_workspace(
                memberships, session_selected_workspace_id
            ):
                return session_selected_workspace_id
            raise NoActiveMembershipError(
                "session workspace selection is not an active membership"
            )
        if preferred_workspace_id is not None and _active_registry_workspace(
            memberships, preferred_workspace_id
        ):
            return preferred_workspace_id

    active = tuple(
        row
        for row in memberships.list_memberships(principal.user_id)
        if row.status == "active"
    )

    if not active:
        if membership_independent:
            raise TrustedWorkspaceSelectionRequiredError(
                "workspace selection is required"
            )
        raise NoActiveMembershipError("active workspace membership is required")

    if len(active) == 1 and not membership_independent:
        return active[0].workspace_id

    if session_selected_workspace_id is not None:
        for row in active:
            if row.workspace_id == session_selected_workspace_id:
                return session_selected_workspace_id
        raise NoActiveMembershipError(
            "session workspace selection is not an active membership"
        )

    if preferred_workspace_id is not None:
        for row in active:
            if row.workspace_id == preferred_workspace_id:
                return preferred_workspace_id

    if membership_independent and len(active) == 1:
        # Explicit registry targets already handled above; sole membership
        # remains a valid fallback when no usable session/preferred was set.
        return active[0].workspace_id

    raise TrustedWorkspaceSelectionRequiredError(
        "workspace selection is required"
    )


def bootstrap_workspace_id_from_settings(settings: Settings) -> str | None:
    """Return env workspace when explicit bootstrap mode is enabled."""
    if not settings.auth.workspace_bootstrap:
        return None
    raw = settings.document_catalog.workspace_id
    if raw is None or not str(raw).strip():
        raise NoActiveMembershipError(
            "AUTH_WORKSPACE_BOOTSTRAP requires DOCUMENT_CATALOG_WORKSPACE_ID"
        )
    return str(raw).strip()


def process_bound_workspace_id_from_settings(settings: Settings) -> str | None:
    """Return the process-bound catalog workspace when configured."""
    raw = settings.document_catalog.workspace_id
    if raw is None or not str(raw).strip():
        return None
    return str(raw).strip()


def resolve_caller_for_principal(
    principal: Principal,
    memberships: MembershipStore,
    *,
    session_selected_workspace_id: str | None = None,
    bootstrap_workspace_id: str | None = None,
    preferred_workspace_id: str | None = None,
    membership_independent: bool = False,
) -> ProjectAccessCaller:
    """Select trusted workspace then resolve ``ProjectAccessCaller``."""
    workspace_id = select_trusted_workspace(
        principal,
        memberships,
        session_selected_workspace_id=session_selected_workspace_id,
        bootstrap_workspace_id=bootstrap_workspace_id,
        preferred_workspace_id=preferred_workspace_id,
        membership_independent=membership_independent,
    )
    return resolve_trusted_project_access_caller(
        principal,
        workspace_id,
        memberships,
        membership_independent=membership_independent,
    )
