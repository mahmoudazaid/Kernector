"""Spike-local ExternalCapabilityCatalog (not production McpToolRegistry)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from spikes.external_mcp_649.inventory import (
    classify_inventory,
    merge_preserved_evidence,
    schema_fingerprint,
)
from spikes.external_mcp_649.models import CapabilityEvidence, ExternalToolDescriptor


class ExternalCapabilityCatalog:
    """In-memory catalog of external MCP tool capability evidence."""

    def __init__(self) -> None:
        self._tools: dict[str, ExternalToolDescriptor] = {}

    def register_from_inventory(
        self,
        *,
        tool_key: str,
        server_identity: str,
        discovered_tools: list[dict[str, Any]] | tuple[dict[str, Any], ...],
        explicit_mappings: Mapping[str, str],
        declared_unsupported: Mapping[str, str] | None = None,
        declared_untested: Mapping[str, str] | None = None,
        server_version: str | None = None,
        protocol_version: str | None = None,
        client_identity: str | None = None,
        client_version: str | None = None,
        workspace_id: str | None = None,
        project_ref: str | None = None,
        destination: str | None = None,
        compatibility_range: str | None = None,
        revalidation_due_at: datetime | None = None,
        runtime_overrides: Mapping[str, CapabilityEvidence] | None = None,
    ) -> ExternalToolDescriptor:
        sanitized, automatic, evidence, fingerprint = classify_inventory(
            discovered_tools=discovered_tools,
            explicit_mappings=explicit_mappings,
            declared_unsupported=declared_unsupported,
            declared_untested=declared_untested,
            server_version=server_version,
            client_identity=client_identity,
            client_version=client_version,
            workspace_id=workspace_id,
            project_ref=project_ref,
            destination=destination,
            runtime_overrides=runtime_overrides,
        )
        previous = self._tools.get(tool_key)
        if previous is not None:
            evidence = merge_preserved_evidence(
                fresh=evidence,
                previous=previous.evidence,
                fingerprint_changed=previous.schema_fingerprint != fingerprint,
                version_changed=previous.server_version != server_version,
                server_identity_changed=previous.server_identity != server_identity,
            )

        descriptor = ExternalToolDescriptor(
            tool_key=tool_key,
            server_identity=server_identity,
            server_version=server_version,
            protocol_version=protocol_version,
            discovered_tools=tuple(sanitized),
            semantic_mappings=dict(explicit_mappings),
            auto_mapping_candidates=automatic,
            compatibility_range=compatibility_range,
            schema_fingerprint=fingerprint,
            registered_at=datetime.now(timezone.utc),
            revalidation_due_at=revalidation_due_at,
            client_identity=client_identity,
            client_version=client_version,
            workspace_id=workspace_id,
            project_ref=project_ref,
            evidence=evidence,
        )
        self._tools[tool_key] = descriptor
        return descriptor

    def get(self, tool_key: str) -> ExternalToolDescriptor | None:
        return self._tools.get(tool_key)

    def list_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def evidence_for(self, tool_key: str, operation: str) -> CapabilityEvidence | None:
        descriptor = self._tools.get(tool_key)
        if descriptor is None:
            return None
        for row in descriptor.evidence:
            if row.operation == operation:
                return row
        return None

    def replace_evidence(
        self, tool_key: str, evidence: tuple[CapabilityEvidence, ...]
    ) -> ExternalToolDescriptor:
        current = self._tools[tool_key]
        updated = ExternalToolDescriptor(
            tool_key=current.tool_key,
            server_identity=current.server_identity,
            server_version=current.server_version,
            protocol_version=current.protocol_version,
            discovered_tools=current.discovered_tools,
            semantic_mappings=dict(current.semantic_mappings),
            auto_mapping_candidates=dict(current.auto_mapping_candidates),
            compatibility_range=current.compatibility_range,
            schema_fingerprint=current.schema_fingerprint,
            registered_at=current.registered_at,
            revalidation_due_at=current.revalidation_due_at,
            client_identity=current.client_identity,
            client_version=current.client_version,
            workspace_id=current.workspace_id,
            project_ref=current.project_ref,
            evidence=evidence,
        )
        self._tools[tool_key] = updated
        return updated

    @staticmethod
    def fingerprint(tools: list[dict[str, Any]]) -> str:
        return schema_fingerprint(tools)
