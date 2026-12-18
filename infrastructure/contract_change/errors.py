"""Infrastructure errors for contract revision and evidence stores."""

from __future__ import annotations


class ContractChangeStoreError(Exception):
    """A revision or evidence write/read failed, or a pair was out of scope."""
