"""Create projects and manage source associations (#372)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import pytest

from application.project.associations import (
    AssociateSource,
    AssociateSourceRequest,
    ConfirmAssociation,
    ConfirmAssociationRequest,
    RemoveAssociation,
    RemoveAssociationRequest,
)
from application.project.projects import CreateProject, CreateProjectRequest
from domain.project.errors import (
    AssociationExistsError,
    ProjectInputError,
    ProjectNotFoundError,
    ProjectRecordVersionConflictError,
    ProjectSlugTakenError,
    SharedScopeConfirmationRequiredError,
)
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from test.application.project.project_fakes import InMemoryProjectStore

LIB = SourceScope("gh-1", "repo", "acme/shared-lib")
ORDERS = SourceScope("gh-1", "repo", "acme/proj-orders")


@pytest.fixture
def store() -> InMemoryProjectStore:
    return InMemoryProjectStore()


def _create(store: InMemoryProjectStore, slug: str) -> str:
    return (
        CreateProject(store=store)
        .execute(CreateProjectRequest(slug.upper(), slug))
        .project_id
    )


def _associate(
    store: InMemoryProjectStore,
    project_id: str,
    scope: SourceScope = LIB,
    acknowledged: frozenset[str] = frozenset(),
) -> SourceAssociation:
    return AssociateSource(store=store).execute(
        AssociateSourceRequest(
            project_id=project_id,
            scope=scope,
            roles=(),
            created_by="operator",
            acknowledged_shared_with=acknowledged,
        )
    )


def test_create_project_generates_an_opaque_id(store: InMemoryProjectStore) -> None:
    project = CreateProject(store=store).execute(
        CreateProjectRequest("Order Intake", "proj")
    )

    assert project.project_id.startswith("prj_")
    assert project.project_id != "proj"
    assert project.version == 1
    with store.read() as tx:
        assert tx.projects.get(project.project_id) == project


def test_slug_collision_is_reported(store: InMemoryProjectStore) -> None:
    _create(store, "proj")

    with pytest.raises(ProjectSlugTakenError):
        _create(store, "proj")


def test_associate_requires_an_existing_project(store: InMemoryProjectStore) -> None:
    with pytest.raises(ProjectNotFoundError):
        _associate(store, "prj_missing")


def test_explicit_association_is_confirmed(store: InMemoryProjectStore) -> None:
    proj = _create(store, "proj")

    association = _associate(store, proj)

    assert association.state is AssociationState.CONFIRMED
    assert association.version == 1


def test_associating_the_same_scope_twice_is_rejected(
    store: InMemoryProjectStore,
) -> None:
    proj = _create(store, "proj")
    _associate(store, proj)

    with pytest.raises(AssociationExistsError):
        _associate(store, proj)


def test_shared_scope_needs_named_acknowledgement(store: InMemoryProjectStore) -> None:
    proj, pay = _create(store, "proj"), _create(store, "pay")
    _associate(store, proj)

    with pytest.raises(SharedScopeConfirmationRequiredError) as raised:
        _associate(store, pay)

    assert raised.value.project_ids == (proj,)
    with store.read() as tx:
        assert tx.associations.get(pay, LIB) is None
    assert _associate(store, pay, acknowledged=frozenset({proj})).project_id == pay


def test_stale_acknowledgement_does_not_cover_a_new_project(
    store: InMemoryProjectStore,
) -> None:
    proj, pay, ops = _create(store, "proj"), _create(store, "pay"), _create(store, "ops")
    _associate(store, proj)
    _associate(store, pay, acknowledged=frozenset({proj}))

    with pytest.raises(SharedScopeConfirmationRequiredError) as raised:
        _associate(store, ops, acknowledged=frozenset({proj}))

    assert raised.value.project_ids == tuple(sorted((proj, pay)))


def test_suggested_association_elsewhere_is_not_a_conflict(
    store: InMemoryProjectStore,
) -> None:
    proj, pay = _create(store, "proj"), _create(store, "pay")
    with store.transaction() as tx:
        tx.associations.add(
            SourceAssociation(proj, LIB, (), AssociationState.SUGGESTED, (), "pack", 1)
        )

    assert _associate(store, pay).state is AssociationState.CONFIRMED


def test_confirm_needs_the_current_version(store: InMemoryProjectStore) -> None:
    proj = _create(store, "proj")
    with store.transaction() as tx:
        tx.associations.add(
            SourceAssociation(
                proj, ORDERS, (), AssociationState.SUGGESTED, (), "pack", 1
            )
        )
    confirm = ConfirmAssociation(store=store)

    with pytest.raises(ProjectRecordVersionConflictError):
        confirm.execute(ConfirmAssociationRequest(proj, ORDERS, expected_version=3))
    confirmed = confirm.execute(
        ConfirmAssociationRequest(proj, ORDERS, expected_version=1)
    )

    assert confirmed.state is AssociationState.CONFIRMED
    assert confirmed.version == 2


def test_remove_needs_the_current_version(store: InMemoryProjectStore) -> None:
    proj = _create(store, "proj")
    _associate(store, proj)
    remove = RemoveAssociation(store=store)

    with pytest.raises(ProjectRecordVersionConflictError):
        remove.execute(RemoveAssociationRequest(proj, LIB, expected_version=2))
    remove.execute(RemoveAssociationRequest(proj, LIB, expected_version=1))

    with store.read() as tx:
        assert tx.associations.get(proj, LIB) is None


@dataclass(frozen=True)
class _Connectors:
    kinds: Mapping[str, frozenset[str]]

    def scope_kinds_for(self, connector_id: str) -> frozenset[str] | None:
        return self.kinds.get(connector_id)


CONNECTORS = _Connectors(
    {"gh-1": frozenset({"repo"}), "jira-1": frozenset({"project_key"})}
)


@pytest.mark.parametrize(
    "scope",
    [
        SourceScope("no-such-connector", "repo", "acme/proj-orders"),
        SourceScope("gh-1", "repository", "acme/proj-orders"),
        SourceScope("jira-1", "repo", "acme/proj-orders"),
    ],
    ids=["unknown-connector", "undeclared-kind", "kind-of-another-connector"],
)
def test_associate_rejects_a_scope_its_connector_does_not_accept(
    store: InMemoryProjectStore, scope: SourceScope
) -> None:
    proj = _create(store, "proj")
    associate = AssociateSource(store=store, connectors=CONNECTORS)

    with pytest.raises(ProjectInputError):
        associate.execute(AssociateSourceRequest(proj, scope, (), "operator"))

    with store.read() as tx:
        assert tx.associations.get(proj, scope) is None
    stored = associate.execute(AssociateSourceRequest(proj, ORDERS, (), "operator"))
    assert stored.state is AssociationState.CONFIRMED


def test_confirm_rejects_a_scope_its_connector_does_not_accept(
    store: InMemoryProjectStore,
) -> None:
    proj = _create(store, "proj")
    unknown = SourceScope("no-such-connector", "repo", "acme/proj-orders")
    suggested = SourceAssociation(
        proj, unknown, (), AssociationState.SUGGESTED, (), "pack", 1
    )
    with store.transaction() as tx:
        tx.associations.add(suggested)
    confirm = ConfirmAssociation(store=store, connectors=CONNECTORS)

    with pytest.raises(ProjectInputError):
        confirm.execute(ConfirmAssociationRequest(proj, unknown, expected_version=1))

    with store.read() as tx:
        assert tx.associations.get(proj, unknown) == suggested


def test_confirm_invokes_after_confirm_after_commit(
    store: InMemoryProjectStore,
) -> None:
    proj = _create(store, "proj")
    suggested = SourceAssociation(
        proj, ORDERS, (), AssociationState.SUGGESTED, (), "pack", 1
    )
    with store.transaction() as tx:
        tx.associations.add(suggested)
    seen: list[tuple[str, SourceScope]] = []

    confirm = ConfirmAssociation(
        store=store,
        after_confirm=lambda project_id, scope: seen.append((project_id, scope)),
    )
    confirm.execute(ConfirmAssociationRequest(proj, ORDERS, expected_version=1))

    assert seen == [(proj, ORDERS)]


def test_remove_invokes_after_remove_after_commit(
    store: InMemoryProjectStore,
) -> None:
    proj = _create(store, "proj")
    _associate(store, proj, ORDERS)
    seen: list[tuple[str, SourceScope]] = []

    remove = RemoveAssociation(
        store=store,
        after_remove=lambda project_id, scope: seen.append((project_id, scope)),
    )
    remove.execute(RemoveAssociationRequest(proj, ORDERS, expected_version=1))

    assert seen == [(proj, ORDERS)]
    with store.read() as tx:
        assert tx.associations.get(proj, ORDERS) is None
