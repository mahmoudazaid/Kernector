"""Cross-workspace rewrite-once + fan-out retrieve (#497)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from application.contracts import RetrieveRequest
from application.cross_workspace.eligibility import EligibleWorkspace
from application.cross_workspace.retrieve import (
    CrossWorkspaceRetrievalError,
    CrossWorkspaceRewriteAndRetrieve,
    stamp_workspace_id,
    workspace_id_from_hit,
)
from application.retrieve_knowledge import RawRetrieveCandidates
from domain.auth.models import WorkspaceMembership
from domain.auth.principal import Principal
from domain.knowledge import (
    DocumentChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from domain.project.access import ProjectAccessCaller


class _MemMemberships:
    def __init__(self, rows: list[WorkspaceMembership]) -> None:
        self.rows = rows

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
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


class _Rewriter:
    def __init__(self, rewritten: str = "rewritten query") -> None:
        self.calls: list[str] = []
        self.rewritten = rewritten

    def rewrite(self, query: str) -> str:
        self.calls.append(query)
        return self.rewritten


def _hit(
    source_id: str,
    *,
    score: float = 0.5,
    index: int = 0,
    project: str = "proj_a",
) -> ScoredChunk:
    ref = SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
    return ScoredChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                ref,
                title=source_id,
                extra={"project_id": project},
            ),
            index=index,
            content=source_id,
        ),
        score=score,
    )


class _FakeRetrieve:
    def __init__(
        self,
        *,
        workspace_id: str,
        vector: tuple[ScoredChunk, ...] = (),
        lexical: tuple[ScoredChunk, ...] = (),
        exact: tuple[ScoredChunk, ...] = (),
        project_map: dict[str, tuple[str, ...]] | None = None,
        fail: BaseException | None = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.vector = vector
        self.lexical = lexical
        self.exact = exact
        self.project_map = project_map or {}
        self.fail = fail
        self.calls = 0

    @property
    def project_ids_for(self):
        def _resolve(reference: SourceReference) -> tuple[str, ...]:
            return self.project_map.get(reference.source_id, ("proj_a",))

        return _resolve

    def raw_retrieve_candidates(
        self,
        request: RetrieveRequest,
        *,
        workspace_id: str,
    ) -> RawRetrieveCandidates:
        del request
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        assert workspace_id == self.workspace_id
        return RawRetrieveCandidates(
            exact=self.exact,
            vector=self.vector,
            lexical=self.lexical,
            workspace_id=workspace_id,
        )

    def assert_hit_sources_consistent(self, hits) -> None:
        del hits


def _orchestrator(
    *,
    retrieves: dict[str, _FakeRetrieve],
    memberships: _MemMemberships,
    principal: Principal,
    policies: dict[str, _FixedPolicy],
    rewriter: _Rewriter | None = None,
    hybrid_alpha: float = 0.5,
    hybrid_enabled: bool = True,
) -> CrossWorkspaceRewriteAndRetrieve:
    return CrossWorkspaceRewriteAndRetrieve(
        rewriter or _Rewriter(),
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda ws: policies[ws],
        retrieve_for_workspace=lambda ws: retrieves[ws],
        hybrid_alpha=hybrid_alpha,
        hybrid_enabled=hybrid_enabled,
        max_input_length=10_000,
        max_workers=4,
    )


def test_stamp_and_read_workspace_id() -> None:
    hit = _hit("doc-1")
    stamped = stamp_workspace_id(hit, "ws_a")
    assert workspace_id_from_hit(stamped) == "ws_a"
    assert workspace_id_from_hit(hit) is None


def test_empty_eligible_returns_empty_without_retrieve() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_empty",
                role="member",
                status="active",
            )
        ]
    )
    retrieves: dict[str, _FakeRetrieve] = {}
    opened: list[str] = []

    def retrieve_for(ws: str) -> _FakeRetrieve:
        opened.append(ws)
        raise AssertionError("must not open store for empty readable")

    orch = CrossWorkspaceRewriteAndRetrieve(
        _Rewriter(),
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda _ws: _FixedPolicy(()),
        retrieve_for_workspace=retrieve_for,
        hybrid_alpha=0.5,
        hybrid_enabled=True,
        max_input_length=10_000,
    )
    result = orch.execute(RetrieveRequest(query="hello", retrieval_limit=5))
    assert result.hits == ()
    assert opened == []
    assert retrieves == {}


def test_one_rewrite_then_fan_out_stamps_workspace_id() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_a",
                role="member",
                status="active",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_b",
                role="member",
                status="active",
            ),
        ]
    )
    hit_a = _hit("doc-a", score=0.9)
    hit_b = _hit("doc-b", score=0.8)
    retrieves = {
        "ws_a": _FakeRetrieve(workspace_id="ws_a", vector=(hit_a,)),
        "ws_b": _FakeRetrieve(workspace_id="ws_b", vector=(hit_b,)),
    }
    rewriter = _Rewriter("rewritten once")
    orch = _orchestrator(
        retrieves=retrieves,
        memberships=memberships,
        principal=principal,
        policies={
            "ws_a": _FixedPolicy(("proj_a",)),
            "ws_b": _FixedPolicy(("proj_a",)),
        },
        rewriter=rewriter,
        hybrid_enabled=False,
    )
    result = orch.execute(RetrieveRequest(query="original", retrieval_limit=5))
    assert rewriter.calls == ["original"]
    assert result.original_query == "original"
    assert result.rewritten_query == "rewritten once"
    assert retrieves["ws_a"].calls == 1
    assert retrieves["ws_b"].calls == 1
    assert {workspace_id_from_hit(h) for h in result.hits} == {"ws_a", "ws_b"}
    assert all(workspace_id_from_hit(h) for h in result.hits)


def test_identity_keys_include_workspace_id_keeps_same_source_across_ws() -> None:
    """Same source_id in two workspaces must both survive fusion/dedup."""
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_a",
                role="member",
                status="active",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_b",
                role="member",
                status="active",
            ),
        ]
    )
    shared = _hit("same-doc", score=0.7)
    retrieves = {
        "ws_a": _FakeRetrieve(workspace_id="ws_a", vector=(shared,)),
        "ws_b": _FakeRetrieve(workspace_id="ws_b", vector=(shared,)),
    }
    orch = _orchestrator(
        retrieves=retrieves,
        memberships=memberships,
        principal=principal,
        policies={
            "ws_a": _FixedPolicy(("proj_a",)),
            "ws_b": _FixedPolicy(("proj_a",)),
        },
        hybrid_enabled=False,
    )
    result = orch.execute(RetrieveRequest(query="q", retrieval_limit=5))
    assert len(result.hits) == 2
    assert {workspace_id_from_hit(h) for h in result.hits} == {"ws_a", "ws_b"}


def test_tie_break_is_deterministic_not_completion_order() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_z",
                role="member",
                status="active",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_a",
                role="member",
                status="active",
            ),
        ]
    )
    # Equal scores → workspace_id tie-break (ws_a before ws_z).
    hit_z = _hit("doc-z", score=0.5)
    hit_a = _hit("doc-a", score=0.5)
    retrieves = {
        "ws_z": _FakeRetrieve(workspace_id="ws_z", vector=(hit_z,)),
        "ws_a": _FakeRetrieve(workspace_id="ws_a", vector=(hit_a,)),
    }
    orch = _orchestrator(
        retrieves=retrieves,
        memberships=memberships,
        principal=principal,
        policies={
            "ws_z": _FixedPolicy(("proj_a",)),
            "ws_a": _FixedPolicy(("proj_a",)),
        },
        hybrid_enabled=False,
    )
    result = orch.execute(RetrieveRequest(query="q", retrieval_limit=5))
    assert [workspace_id_from_hit(h) for h in result.hits] == ["ws_a", "ws_z"]


def test_eligible_workspace_failure_raises_before_returning_hits() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_ok",
                role="member",
                status="active",
            ),
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_bad",
                role="member",
                status="active",
            ),
        ]
    )
    retrieves = {
        "ws_ok": _FakeRetrieve(
            workspace_id="ws_ok", vector=(_hit("doc-ok", score=0.9),)
        ),
        "ws_bad": _FakeRetrieve(
            workspace_id="ws_bad",
            fail=RuntimeError("index down"),
        ),
    }
    orch = _orchestrator(
        retrieves=retrieves,
        memberships=memberships,
        principal=principal,
        policies={
            "ws_ok": _FixedPolicy(("proj_a",)),
            "ws_bad": _FixedPolicy(("proj_a",)),
        },
        hybrid_enabled=False,
    )
    with pytest.raises(CrossWorkspaceRetrievalError):
        orch.execute(RetrieveRequest(query="q", retrieval_limit=5))


def test_unauthorized_project_dropped_before_pool() -> None:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id="ws_a",
                role="member",
                status="active",
            )
        ]
    )
    allowed = _hit("doc-allowed", score=0.9, project="proj_a")
    denied = _hit("doc-denied", score=0.95, project="proj_secret")
    retrieves = {
        "ws_a": _FakeRetrieve(
            workspace_id="ws_a",
            vector=(allowed, denied),
            project_map={
                "doc-allowed": ("proj_a",),
                "doc-denied": ("proj_secret",),
            },
        )
    }
    orch = _orchestrator(
        retrieves=retrieves,
        memberships=memberships,
        principal=principal,
        policies={"ws_a": _FixedPolicy(("proj_a",))},
        hybrid_enabled=False,
    )
    result = orch.execute(RetrieveRequest(query="q", retrieval_limit=5))
    assert len(result.hits) == 1
    assert result.hits[0].chunk.reference.source_id == "doc-allowed"


def test_eligible_workspace_type_roundtrip() -> None:
    row = EligibleWorkspace(
        workspace_id="ws_a",
        readable_projects=frozenset({"proj_a"}),
    )
    assert row.workspace_id == "ws_a"
    assert "proj_a" in row.readable_projects
