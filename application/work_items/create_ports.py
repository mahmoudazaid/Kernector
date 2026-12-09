"""Ports for work-item creation (#648).

Protocols only — adapters land in later stories (#653, #655).
"""

from __future__ import annotations

from typing import Protocol

from application.work_items.create_models import (
    CreateMetadata,
    CreateOutcome,
    CreateWorkItemPayload,
)
from application.work_items.models import CreateRequest, WorkItemCaller


class WorkItemCreateMetadataSource(Protocol):
    """Resolve create metadata for one caller and create request."""

    def get(self, caller: WorkItemCaller, request: CreateRequest) -> CreateMetadata: ...


class WorkItemCreator(Protocol):
    """Execute an approved create against a provider (#653)."""

    def create(
        self,
        caller: WorkItemCaller,
        payload: CreateWorkItemPayload,
        *,
        metadata: CreateMetadata,
    ) -> CreateOutcome: ...


class WorkItemCreateReconciler(Protocol):
    """Resolve an ambiguous create (#653). Separate from Creator — optional."""

    def reconcile(
        self,
        caller: WorkItemCaller,
        payload: CreateWorkItemPayload,
        *,
        ambiguous: CreateOutcome,
    ) -> CreateOutcome: ...
