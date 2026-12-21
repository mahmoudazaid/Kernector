"""Bind contract-change stores to one trusted workspace key."""

from __future__ import annotations

from infrastructure.contract_change.errors import ContractChangeStoreError


def require_workspace_uuid(workspace_uuid: str) -> str:
    """Return the trusted workspace key persisted in ``workspace_uuid``.

    Until the ADR 0006 cutover finishes, the trusted key may still be a
    legacy workspace id such as ``local``. Blank keys are rejected. This
    helper does not import retired ``require_workspace_id`` validators.
    ADR 0021 D12 rule 1 assigns the SQLite remap of this key to #594.

    Args:
        workspace_uuid (str): Trusted caller workspace key.

    Returns:
        str: The stripped trusted workspace key.

    Raises:
        ContractChangeStoreError: The key is not a non-empty string.
    """
    if not isinstance(workspace_uuid, str) or not workspace_uuid.strip():
        raise ContractChangeStoreError("workspace key is invalid")
    return workspace_uuid.strip()
