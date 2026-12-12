"""#509: HITL ToolApprovalPolicy is identity-agnostic (authorization ≠ approval)."""

from __future__ import annotations

from domain.tool_approval import ToolApprovalPolicy


def test_policy_requires_approval_regardless_of_principal_role_labels() -> None:
    """Active System Admin identity does not appear in ToolApprovalPolicy."""
    policy = ToolApprovalPolicy(
        require_approval=frozenset({"software_delivery.create_xray_tests"})
    )
    for principal_label in (
        "system_admin",
        "workspace_admin",
        "member",
        "viewer",
        "usr_system_admin",
    ):
        del principal_label  # policy has no principal argument by design
        assert (
            policy.requires_approval("software_delivery.create_xray_tests") is True
        )
        assert policy.requires_approval("software_delivery.safe_read") is False
