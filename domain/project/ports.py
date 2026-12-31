"""Ports for project persistence, scope resolution and evidence.

Repositories are workspace-bound at construction and reached only through a
:class:`ProjectUnitOfWork` so multi-record operations commit or roll back
together.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from domain.knowledge import CatalogDocument
from domain.project.context_outcomes import SyncOutcome
from domain.project.models import (
    AssociationEvidence,
    Project,
    ProjectComponent,
    SourceAssociation,
    SourceScope,
)


class ProjectRepository(Protocol):
    def add(self, project: Project) -> None:
        """Insert ``project``.

        Raises:
            ProjectSlugTakenError: The slug is used by another project.
        """
        ...

    def get(self, project_id: str) -> Project | None: ...

    def list(self) -> tuple[Project, ...]: ...


class SourceAssociationRepository(Protocol):
    def add(self, association: SourceAssociation) -> SourceAssociation:
        """Insert ``association`` and return it as stored.

        Versions are never reused for the same project and scope: after a
        removal the stored version continues past the removed one.

        Raises:
            AssociationExistsError: The project already has this scope.
        """
        ...

    def get(self, project_id: str, scope: SourceScope) -> SourceAssociation | None: ...

    def update(
        self, association: SourceAssociation, *, expected_version: int
    ) -> SourceAssociation:
        """Store ``association`` at ``expected_version + 1`` and return it.

        Raises:
            AssociationNotFoundError: No association for this project and scope.
            ProjectRecordVersionConflictError: The stored version differs.
        """
        ...

    def delete(
        self, project_id: str, scope: SourceScope, *, expected_version: int
    ) -> None:
        """Delete one association with compare-and-swap.

        Raises:
            AssociationNotFoundError: No association for this project and scope.
            ProjectRecordVersionConflictError: The stored version differs.
        """
        ...

    def for_project(self, project_id: str) -> tuple[SourceAssociation, ...]: ...

    def for_scope(self, scope: SourceScope) -> tuple[SourceAssociation, ...]: ...


class ProjectComponentRepository(Protocol):
    def add(self, component: ProjectComponent) -> None:
        """Insert ``component`` and its members.

        Raises:
            AssociationExistsError: A member already exists in the project.
        """
        ...

    def get(self, project_id: str, component_id: str) -> ProjectComponent | None: ...

    def update(
        self, component: ProjectComponent, *, expected_version: int
    ) -> ProjectComponent:
        """Replace name and members at ``expected_version + 1``.

        Raises:
            ComponentNotFoundError: No such component in the project.
            ProjectRecordVersionConflictError: The stored version differs.
            AssociationExistsError: A member already exists in another component.
        """
        ...

    def delete(
        self, project_id: str, component_id: str, *, expected_version: int
    ) -> None:
        """Delete a component and its members with compare-and-swap."""
        ...

    def for_project(self, project_id: str) -> tuple[ProjectComponent, ...]: ...


class ProjectTransaction(Protocol):
    """Repositories bound to one transaction."""

    @property
    def projects(self) -> ProjectRepository: ...

    @property
    def associations(self) -> SourceAssociationRepository: ...

    @property
    def components(self) -> ProjectComponentRepository: ...


class ProjectUnitOfWork(Protocol):
    def transaction(self) -> AbstractContextManager[ProjectTransaction]:
        """Open a write transaction; commit on clean exit, roll back on error.

        Writers are serialized, so checks made inside the transaction still
        hold when it commits.
        """
        ...

    def read(self) -> AbstractContextManager[ProjectTransaction]:
        """Open a consistent read-only snapshot."""
        ...


class SourceScopeResolver(Protocol):
    """Connector-owned mapping from a catalog document to its scope.

    Optional capability: ``scan_identity_cache()`` may return a context manager
    that scopes expensive identity-store reads to one assemble scan. Callers
    such as ``collect_project_descriptor_signals`` and the dependency scan
    discover it via ``getattr``;
    resolvers that omit it stay store-fresh on every ``scopes_for`` call.
    """

    @property
    def scope_kinds(self) -> frozenset[str]:
        """Scope kinds this connector accepts in an association."""
        ...

    @property
    def component_forming_scope_kinds(self) -> frozenset[str]: ...

    def scopes_for(self, document: CatalogDocument) -> tuple[SourceScope, ...]:
        """Return the document's scopes, or ``()`` for an unsupported identity."""
        ...

    def path_for(self, document: CatalogDocument) -> str | None:
        """Return the document's path within its scope, or ``None``."""
        ...


class ConnectorScopeKinds(Protocol):
    """Scope kinds accepted by each configured connector."""

    def scope_kinds_for(self, connector_id: str) -> frozenset[str] | None:
        """Return the kinds ``connector_id`` accepts, or ``None`` if not configured."""
        ...


class ContextVocabulary(Protocol):
    """Context tokens registered by enabled packs."""

    @property
    def contexts(self) -> tuple[str, ...]: ...


class AssociationEvidenceSource(Protocol):
    """Provider-declared links between scopes (Jira remote links, for example)."""

    def evidence(self) -> Sequence[AssociationEvidence]: ...


class TokenCounter(Protocol):
    """Estimate token cost for context-bundle budgeting (#673)."""

    def count(self, text: str) -> int:
        """Return a non-negative token estimate for *text*."""
        ...


@dataclass(frozen=True, slots=True)
class ConflictCitation:
    """One source identity+revision cited by an approved decision (#675)."""

    source_type: str
    source_id: str
    revision: str


@dataclass(frozen=True, slots=True)
class ApprovedMemoryItem:
    """Approved project-memory candidate for the bundle memory section (#331/#673)."""

    item_id: str
    text: str
    review_state: str = "current"
    source_type: str = "project_memory"
    source_id: str = ""
    revision: str = ""
    association: str = ""
    cites: tuple[ConflictCitation, ...] = ()


class ApprovedMemoryPort(Protocol):
    """Optional approved-memory read for context assembly (#673)."""

    def list_approved(self, project_id: str) -> tuple[ApprovedMemoryItem, ...]:
        """Return approved memory items for *project_id*."""
        ...


@dataclass(frozen=True, slots=True)
class AssociationSyncStatus:
    """Sync outcome for one project source association (#675; adapter in #678)."""

    scope: SourceScope
    last_synced_at: datetime | None
    revision: str | None
    last_sync_outcome: SyncOutcome


class SyncStatusPort(Protocol):
    """Read per-association sync outcomes for context freshness (#675)."""

    def statuses_for(
        self,
        project_id: str,
        associations: Sequence[SourceAssociation],
    ) -> tuple[AssociationSyncStatus, ...]:
        """Return one status per requested association.

        Missing associations produce no row. Adapter failures must fail closed
        to ``unknown`` without fabricating timestamps.
        """
        ...
