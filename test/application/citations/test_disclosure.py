"""CitationDisclosure security matrix (#697 findings 1–3, 8, 10)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from application.citations.disclosure import (
    CitationDisclosure,
    DisclosureOutcome,
    TrustedCitationScope,
)
from application.citations.navigation import CitationNavigation
from application.citations.parent import ParentSourceReference
from application.citations.url_policy import (
    CitationUrlDecision,
    TrustedOriginSet,
)
from application.contracts import Citation
from domain.auth.authorization import AuthScope, RoleAssignments
from domain.auth.principal import Principal
from domain.knowledge import SourceReference, SourceType
from domain.project.access import ProjectAccessCaller


@dataclass
class _AccessPolicy:
    allowed: set[str]

    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        return project_id in self.allowed

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        return tuple(sorted(self.allowed))


@dataclass
class _Authz:
    allow: bool = True

    def allows(
        self,
        assignments: RoleAssignments,
        permission: str,
        scope: AuthScope,
    ) -> bool:
        return self.allow


@dataclass
class _UrlPolicy:
    reject: set[str]

    def evaluate(self, uri: str, *, trusted_origins: TrustedOriginSet):
        if uri in self.reject:
            return CitationUrlDecision(allowed=False, reason="untrusted_origin")
        return CitationUrlDecision(allowed=True)


def _ref() -> SourceReference:
    return SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)


def _citation(**kwargs) -> Citation:
    defaults = {
        "reference": _ref(),
        "quote": "secret excerpt",
        "chunk_index": 3,
        "workspace_id": "ws_a",
        "workspace_name": None,
        "title": "Runbook",
        "canonical_uri": "https://github.com/acme/repo",
    }
    defaults.update(kwargs)
    return Citation(**defaults)


def _disclose(
    citation: Citation,
    *,
    evidence_scope: TrustedCitationScope | None = TrustedCitationScope(
        "ws_a", "proj_a"
    ),
    parent_scope: TrustedCitationScope | None = None,
    access_allowed: set[str] | None = None,
    authz_allow: bool = True,
    reject_uris: set[str] | None = None,
    policy_for_workspace=None,
    authz_policy=None,
    assignments=None,
    url_policy=None,
    origins_for_workspace=None,
) -> DisclosureOutcome:
    allowed = access_allowed if access_allowed is not None else {"proj_a"}
    disclosure = CitationDisclosure()
    principal = Principal(user_id="usr_1", username="alice")

    def _factory(workspace_id: str) -> _AccessPolicy:
        return _AccessPolicy(allowed=allowed)

    def _origins(workspace_id: str) -> TrustedOriginSet:
        return TrustedOriginSet(origins=frozenset())

    return disclosure.disclose(
        citation,
        principal=principal,
        evidence_scope=evidence_scope,
        parent_scope=parent_scope,
        policy_for_workspace=(
            policy_for_workspace if policy_for_workspace is not None else _factory
        ),
        authz_policy=authz_policy if authz_policy is not None else _Authz(authz_allow),
        assignments=assignments if assignments is not None else RoleAssignments(),
        url_policy=(
            url_policy
            if url_policy is not None
            else _UrlPolicy(reject=reject_uris or set())
        ),
        origins_for_workspace=(
            origins_for_workspace
            if origins_for_workspace is not None
            else _origins
        ),
    )


def test_omit_when_evidence_scope_missing() -> None:
    outcome = _disclose(_citation(), evidence_scope=None)
    assert outcome.omitted is True
    assert outcome.citation is None


def test_omit_when_citation_workspace_missing() -> None:
    outcome = _disclose(_citation(workspace_id=None))
    assert outcome.omitted is True


def test_omit_when_workspace_stamp_mismatches_scope() -> None:
    outcome = _disclose(
        _citation(workspace_id="ws_b"),
        evidence_scope=TrustedCitationScope("ws_a", "proj_a"),
    )
    assert outcome.omitted is True


def test_omit_when_dual_gate_denies_access() -> None:
    outcome = _disclose(_citation(), access_allowed=set())
    assert outcome.omitted is True


def test_omit_when_authz_denies() -> None:
    outcome = _disclose(_citation(), authz_allow=False)
    assert outcome.omitted is True


def test_omit_when_policy_factory_unavailable() -> None:
    outcome = _disclose(_citation(), policy_for_workspace=None)  # type: ignore[arg-type]
    # explicit None passed through helper — override by calling disclose directly
    disclosure = CitationDisclosure()
    outcome = disclosure.disclose(
        _citation(),
        principal=Principal("usr_1", "alice"),
        evidence_scope=TrustedCitationScope("ws_a", "proj_a"),
        parent_scope=None,
        policy_for_workspace=None,
        authz_policy=_Authz(),
        assignments=RoleAssignments(),
        url_policy=_UrlPolicy(set()),
        origins_for_workspace=lambda _w: TrustedOriginSet(origins=frozenset()),
    )
    assert outcome.omitted is True


def test_authorized_keeps_fields() -> None:
    citation = _citation()
    outcome = _disclose(citation)
    assert outcome.kind == "citation"
    assert outcome.citation is not None
    assert outcome.citation.quote == "secret excerpt"
    assert outcome.citation.reference == citation.reference
    assert outcome.citation.canonical_uri == citation.canonical_uri


def test_uri_reject_strips_uri_and_sets_unavailable() -> None:
    citation = _citation(canonical_uri="https://evil.example/x")
    outcome = _disclose(citation, reject_uris={"https://evil.example/x"})
    assert outcome.citation is not None
    assert outcome.citation.canonical_uri is None
    assert outcome.citation.quote == "secret excerpt"
    assert outcome.citation.navigation == CitationNavigation(
        status="unavailable", reason="not_resolvable"
    )


def test_origins_factory_failure_strips_uri_fail_closed() -> None:
    """Origins factory errors must not abort disclose() (fail closed on URI)."""

    def boom(_workspace_id: str) -> TrustedOriginSet:
        raise RuntimeError("jira config unavailable")

    citation = _citation(canonical_uri="https://github.com/a/b")
    outcome = _disclose(citation, origins_for_workspace=boom)
    assert outcome.kind == "citation"
    assert outcome.citation is not None
    assert outcome.citation.canonical_uri is None
    assert outcome.citation.quote == "secret excerpt"
    assert outcome.citation.navigation == CitationNavigation(
        status="unavailable", reason="not_resolvable"
    )


def test_origins_factory_failure_with_missing_uri_keeps_citation() -> None:
    def boom(_workspace_id: str) -> TrustedOriginSet:
        raise RuntimeError("should not be called for missing uri")

    citation = _citation(canonical_uri=None)
    outcome = _disclose(citation, origins_for_workspace=boom)
    assert outcome.kind == "citation"
    assert outcome.citation is not None
    assert outcome.citation.canonical_uri is None
    assert outcome.citation.quote == "secret excerpt"


def test_parent_omitted_without_leaking_on_deny() -> None:
    parent = ParentSourceReference(
        source_id="parent-1",
        source_type="jira_issue",
        title="Parent",
        canonical_uri="https://jira.example/browse/P-1",
        workspace_id="ws_parent",
    )
    citation = _citation(parent_source=parent)
    outcome = _disclose(
        citation,
        parent_scope=TrustedCitationScope("ws_parent", "proj_parent"),
        access_allowed={"proj_a"},  # parent project not readable
    )
    assert outcome.citation is not None
    assert outcome.citation.parent_source is None


def test_parent_and_evidence_scopes_are_independent() -> None:
    parent = ParentSourceReference(
        source_id="parent-1",
        source_type="jira_issue",
        title="Parent",
        canonical_uri="https://jira.example/browse/P-1",
        workspace_id="ws_parent",
    )
    citation = _citation(parent_source=parent)

    def factory(workspace_id: str) -> _AccessPolicy:
        if workspace_id == "ws_a":
            return _AccessPolicy({"proj_a"})
        if workspace_id == "ws_parent":
            return _AccessPolicy({"proj_parent"})
        return _AccessPolicy(set())

    outcome = _disclose(
        citation,
        parent_scope=TrustedCitationScope("ws_parent", "proj_parent"),
        policy_for_workspace=factory,
    )
    assert outcome.citation is not None
    assert outcome.citation.parent_source is not None
    assert outcome.citation.parent_source.authorization_result == "allowed"
    assert (
        outcome.citation.parent_source.canonical_uri
        == "https://jira.example/browse/P-1"
    )


def test_parent_scope_missing_omits_parent_only() -> None:
    parent = ParentSourceReference(
        source_id="parent-1",
        source_type="jira_issue",
        workspace_id="ws_parent",
    )
    outcome = _disclose(_citation(parent_source=parent), parent_scope=None)
    assert outcome.citation is not None
    assert outcome.citation.parent_source is None
    assert outcome.citation.quote == "secret excerpt"


def test_no_caller_workspace_fallback_for_missing_stamp() -> None:
    """Missing citation.workspace_id must omit — never use caller workspace."""
    outcome = _disclose(
        _citation(workspace_id=None),
        evidence_scope=TrustedCitationScope("ws_caller", "proj_a"),
    )
    assert outcome.omitted is True


def test_trusted_scope_rejects_blank_ids() -> None:
    with pytest.raises(ValueError):
        TrustedCitationScope("", "proj")
    with pytest.raises(ValueError):
        TrustedCitationScope("ws", "  ")
