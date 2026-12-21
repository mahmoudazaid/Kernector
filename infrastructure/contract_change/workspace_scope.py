"""Bind contract-change stores to the ADR 0006 workspace UUID."""

from __future__ import annotations

from domain.auth.workspace_identity import WorkspaceIdentityError, parse_workspace_uuid
from infrastructure.contract_change.errors import ContractChangeStoreError


def require_workspace_uuid(workspace_uuid: str) -> str:
    """Return the canonical workspace UUID, or raise a store error.

    Args:
        workspace_uuid (str): Trusted caller workspace UUID.

    Returns:
        str: Canonical UUID string.

    Raises:
        ContractChangeStoreError: The value is not a valid workspace UUID.
    """
    try:
        return parse_workspace_uuid(workspace_uuid).value
    except WorkspaceIdentityError as error:
        raise ContractChangeStoreError("workspace_uuid is invalid") from error
