"""Citation disclosure: auth dual-gate + URL redaction (ADR 0020 D4/D6/D10 / #697).

Uses domain ports only — never imports ``composition``. Callers (#696) must
supply ``TrustedCitationScope`` from trusted pipeline provenance; there is no
caller-workspace fallback for evidence or parent.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from application.citations.navigation import CitationNavigation
from application.citations.parent import ParentSourceReference
from application.citations.url_policy import (
    CitationUrlPolicy,
    TrustedOriginSet,
)
from application.contracts import Citation
from domain.auth.authorization import (
    AuthScope,
    AuthorizationPolicy,
    RoleAssignments,
)
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy

PolicyFactory = Callable[[str], ProjectAccessPolicy]
OriginsFactory = Callable[[str], TrustedOriginSet]

DisclosureKind = Literal["omitted", "citation"]


@dataclass(frozen=True, slots=True)
class TrustedCitationScope:
    """Disclosure-time trusted workspace/project stamp for evidence or parent."""

    workspace_id: str
    project_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.workspace_id, str) or not self.workspace_id.strip():
            raise ValueError("workspace_id must be a non-blank string")
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be a non-blank string")
        object.__setattr__(self, "workspace_id", self.workspace_id.strip())
        object.__setattr__(self, "project_id", self.project_id.strip())


@dataclass(frozen=True, slots=True)
class DisclosureOutcome:
    """Result of disclosing one citation to a principal."""

    kind: DisclosureKind
    citation: Citation | None = None

    def __post_init__(self) -> None:
        if self.kind == "omitted" and self.citation is not None:
            raise ValueError("omitted outcomes must not carry a citation")
        if self.kind == "citation" and self.citation is None:
            raise ValueError("citation outcomes require a Citation")

    @property
    def omitted(self) -> bool:
        return self.kind == "omitted"


class CitationDisclosure:
    """Authorize and URL-sanitize citations for Chat/MCP surfaces."""

    def disclose(
        self,
        citation: Citation,
        *,
        principal: Principal,
        evidence_scope: TrustedCitationScope | None,
        parent_scope: TrustedCitationScope | None,
        policy_for_workspace: PolicyFactory | None,
        authz_policy: AuthorizationPolicy | None,
        assignments: RoleAssignments | None,
        url_policy: CitationUrlPolicy | None,
        origins_for_workspace: OriginsFactory | None,
    ) -> DisclosureOutcome:
        """Return omitted or a sanitized citation.

        Fail closed when scopes, policies, or origin factories are unavailable.
        Unauthorized evidence → omit the entire citation (no quote/reference
        leak). URI policy failure on authorized evidence → keep citation with
        cleared URI fields and ``navigation=unavailable``.
        """
        if not _valid_evidence_scope(citation, evidence_scope):
            return DisclosureOutcome(kind="omitted")
        assert evidence_scope is not None
        if (
            policy_for_workspace is None
            or authz_policy is None
            or assignments is None
            or url_policy is None
            or origins_for_workspace is None
        ):
            return DisclosureOutcome(kind="omitted")
        if not _dual_gate_allows(
            principal=principal,
            scope=evidence_scope,
            policy_for_workspace=policy_for_workspace,
            authz_policy=authz_policy,
            assignments=assignments,
        ):
            return DisclosureOutcome(kind="omitted")

        working = citation
        working = _apply_uri_policy(
            working,
            url_policy=url_policy,
            origins_for_workspace=origins_for_workspace,
            workspace_id=evidence_scope.workspace_id,
        )
        working = _disclose_parent(
            working,
            principal=principal,
            parent_scope=parent_scope,
            policy_for_workspace=policy_for_workspace,
            authz_policy=authz_policy,
            assignments=assignments,
            url_policy=url_policy,
            origins_for_workspace=origins_for_workspace,
        )
        return DisclosureOutcome(kind="citation", citation=working)


def _valid_evidence_scope(
    citation: Citation, evidence_scope: TrustedCitationScope | None
) -> bool:
    if evidence_scope is None:
        return False
    if citation.workspace_id is None or not citation.workspace_id.strip():
        return False
    return citation.workspace_id == evidence_scope.workspace_id


def _dual_gate_allows(
    *,
    principal: Principal,
    scope: TrustedCitationScope,
    policy_for_workspace: PolicyFactory,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    try:
        access_policy = policy_for_workspace(scope.workspace_id)
    except Exception:
        return False
    caller = ProjectAccessCaller(
        principal=principal, workspace_id=scope.workspace_id
    )
    try:
        if not access_policy.can_read(caller, scope.project_id):
            return False
        return authz_policy.allows(
            assignments,
            "project.read",
            AuthScope.project(scope.workspace_id, scope.project_id),
        )
    except Exception:
        return False


def _apply_uri_policy(
    citation: Citation,
    *,
    url_policy: CitationUrlPolicy,
    origins_for_workspace: OriginsFactory,
    workspace_id: str,
) -> Citation:
    uri = citation.canonical_uri
    if uri is None:
        return citation
    try:
        origins = origins_for_workspace(workspace_id)
        decision = url_policy.evaluate(uri, trusted_origins=origins)
        decision_allowed = decision.allowed
    except Exception:
        decision_allowed = False
    if decision_allowed:
        return citation
    return replace(
        citation,
        canonical_uri=None,
        navigation=CitationNavigation(
            status="unavailable", reason="not_resolvable"
        ),
    )


def _disclose_parent(
    citation: Citation,
    *,
    principal: Principal,
    parent_scope: TrustedCitationScope | None,
    policy_for_workspace: PolicyFactory,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    url_policy: CitationUrlPolicy,
    origins_for_workspace: OriginsFactory,
) -> Citation:
    parent = citation.parent_source
    if parent is None:
        return citation
    if parent_scope is None:
        return replace(citation, parent_source=None)
    if parent.workspace_id is not None and parent.workspace_id != parent_scope.workspace_id:
        return replace(citation, parent_source=None)
    if not _dual_gate_allows(
        principal=principal,
        scope=parent_scope,
        policy_for_workspace=policy_for_workspace,
        authz_policy=authz_policy,
        assignments=assignments,
    ):
        return replace(citation, parent_source=None)

    updated = replace(parent, authorization_result="allowed")
    if updated.canonical_uri is not None:
        try:
            origins = origins_for_workspace(parent_scope.workspace_id)
            decision = url_policy.evaluate(
                updated.canonical_uri, trusted_origins=origins
            )
            allowed = decision.allowed
        except Exception:
            allowed = False
        if not allowed:
            updated = replace(updated, canonical_uri=None)
    return replace(citation, parent_source=updated)
