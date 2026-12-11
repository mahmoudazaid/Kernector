"""Spike-local External MCP capability catalog and client-mediated PoC (#649).

Not registered in production ``McpToolRegistry`` or pack ``build_mcp_tools``.
"""

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.models import (
    CapabilityEvidence,
    ExternalToolDescriptor,
    HandoffDescriptor,
    OutcomeRecord,
)

__all__ = [
    "CapabilityEvidence",
    "ExternalCapabilityCatalog",
    "ExternalToolDescriptor",
    "HandoffDescriptor",
    "OutcomeRecord",
]
