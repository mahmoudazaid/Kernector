"""Live external MCP verification workflow (spike #649).

Offline fixtures and schema imports are never live. When live mode is
requested, missing prerequisites yield ``BLOCKED`` (non-zero), not success.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Mapping

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.first_use_probe import (
    ProbeObservationBundle,
    ProbeStepObservation,
    authorize_capability_probe,
    evaluate_probe_bundle,
)
from spikes.external_mcp_649.sanitizer import (
    find_unsanitized_secrets,
    sanitize_tools_list,
    sanitize_value,
)

LiveStatus = Literal["NOT_REQUESTED", "PASS", "BLOCKED", "FAIL"]

REQUIRED_LIVE_ENV = (
    "KERNECTOR_649_LIVE_CAPTURE_JSON",
    "KERNECTOR_649_LIVE_PROJECT_REF",
    "KERNECTOR_649_LIVE_APPROVED_BY",
)

# Back-compat: tools-only JSON is insufficient for live create verification.
DEPRECATED_TOOLS_ONLY_ENV = "KERNECTOR_649_LIVE_TOOLS_JSON"

FIXTURE_MARKERS = frozenset(
    {
        "fixture",
        "fixtures",
        "offline",
        "published-docs-snapshot",
        "fixture-0.1",
    }
)


@dataclass(frozen=True, slots=True)
class LivePrerequisiteResult:
    status: LiveStatus
    reasons: tuple[str, ...] = field(default_factory=tuple)
    capture_path: Path | None = None
    project_ref: str | None = None
    approved_by: str | None = None
    isolation_confirmed: bool = False


@dataclass(frozen=True, slots=True)
class LiveVerificationResult:
    status: LiveStatus
    reasons: tuple[str, ...] = field(default_factory=tuple)
    tool_key: str | None = None
    create_status: str | None = None
    claimed_identifier: str | None = None
    metadata_ops_checked: tuple[str, ...] = ()


def live_probe_requested(environ: Mapping[str, str] | None = None) -> bool:
    env = environ if environ is not None else os.environ
    return env.get("KERNECTOR_649_LIVE_PROBE") == "1"


def check_live_prerequisites(
    environ: Mapping[str, str] | None = None,
) -> LivePrerequisiteResult:
    """Validate live-mode env. Missing inputs → BLOCKED (never silent skip)."""
    env = environ if environ is not None else os.environ
    if not live_probe_requested(env):
        return LivePrerequisiteResult(status="NOT_REQUESTED", reasons=("live_not_requested",))

    reasons: list[str] = []
    capture_raw = (env.get("KERNECTOR_649_LIVE_CAPTURE_JSON") or "").strip()
    tools_only = (env.get(DEPRECATED_TOOLS_ONLY_ENV) or "").strip()
    project_ref = (env.get("KERNECTOR_649_LIVE_PROJECT_REF") or "").strip()
    approved_by = (env.get("KERNECTOR_649_LIVE_APPROVED_BY") or "").strip()
    isolation = env.get("KERNECTOR_649_LIVE_ISOLATION_CONFIRMED", "").strip() == "1"

    if tools_only and not capture_raw:
        reasons.append(
            "tools_list_only_insufficient_use_KERNECTOR_649_LIVE_CAPTURE_JSON"
        )
    if not capture_raw:
        reasons.append("missing_KERNECTOR_649_LIVE_CAPTURE_JSON")
    if not project_ref:
        reasons.append("missing_KERNECTOR_649_LIVE_PROJECT_REF")
    if not approved_by:
        reasons.append("missing_KERNECTOR_649_LIVE_APPROVED_BY")
    if not isolation:
        reasons.append("missing_KERNECTOR_649_LIVE_ISOLATION_CONFIRMED=1")

    capture_path: Path | None = None
    if capture_raw:
        capture_path = Path(capture_raw).expanduser()
        if not capture_path.is_file():
            reasons.append(f"capture_file_not_found:{capture_path}")
            capture_path = None
        else:
            # Reject committed offline fixtures / example templates as "live".
            parts = {part.lower() for part in capture_path.parts}
            name = capture_path.name.lower()
            if "fixtures" in parts:
                reasons.append("capture_path_under_fixtures_not_live")
            if ".example." in name or name.endswith(".example.json"):
                reasons.append("example_capture_not_live")

    if reasons:
        return LivePrerequisiteResult(
            status="BLOCKED",
            reasons=tuple(reasons),
            capture_path=capture_path,
            project_ref=project_ref or None,
            approved_by=approved_by or None,
            isolation_confirmed=isolation,
        )
    assert capture_path is not None
    return LivePrerequisiteResult(
        status="PASS",
        reasons=("prerequisites_ok",),
        capture_path=capture_path,
        project_ref=project_ref,
        approved_by=approved_by,
        isolation_confirmed=True,
    )


def _looks_like_fixture_capture(data: Mapping[str, Any], path: Path) -> list[str]:
    problems: list[str] = []
    if data.get("live") is not True:
        problems.append("capture_missing_live_true")
    if data.get("source") in {"fixture", "offline", "schema_import"}:
        problems.append(f"capture_source_not_live:{data.get('source')}")
    identity = str(data.get("server_identity", "")).lower()
    version = str(data.get("server_version", "")).lower()
    for marker in FIXTURE_MARKERS:
        if marker in identity or marker in version or marker in path.name.lower():
            problems.append(f"capture_looks_like_fixture:{marker}")
            break
    return problems


def load_live_capture(path: Path) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """Load and validate a live capture package (tools/list + tools/call)."""
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        return None, (f"capture_unreadable:{exc}",)
    if not isinstance(data, dict):
        return None, ("capture_must_be_object",)

    problems = _looks_like_fixture_capture(data, path)
    for key in (
        "tool_key",
        "server_identity",
        "client_identity",
        "tools_list",
        "explicit_mappings",
        "calls",
        "evidence_kind",
    ):
        if key not in data:
            problems.append(f"capture_missing_{key}")

    tools = data.get("tools_list")
    if not isinstance(tools, list) or not tools:
        problems.append("capture_tools_list_empty")

    calls = data.get("calls")
    if not isinstance(calls, list) or not calls:
        problems.append("capture_calls_empty_not_live_verification")

    evidence_kind = data.get("evidence_kind")
    if evidence_kind not in {"observed_mcp_transcript", "operator_attested"}:
        problems.append("capture_evidence_kind_invalid")

    if evidence_kind == "operator_attested":
        if not data.get("claimed_identifier") or not data.get(
            "operator_attestation_note"
        ):
            problems.append("operator_attestation_incomplete")

    if problems:
        return None, tuple(problems)

    # Sanitize before any further processing / optional evidence write.
    sanitized_tools = sanitize_tools_list(tools)
    sanitized_calls: list[dict[str, Any]] = []
    for index, call in enumerate(calls):
        if not isinstance(call, dict):
            return None, (f"capture_call_{index}_not_object",)
        if "tool" not in call:
            return None, (f"capture_call_{index}_missing_tool",)
        sanitized_calls.append(
            {
                "tool": call["tool"],
                "arguments": sanitize_value(call.get("arguments") or {}),
                "result": sanitize_value(call.get("result")),
                "ok": bool(call.get("ok", True)),
                "error_class": call.get("error_class"),
            }
        )
        leaks = find_unsanitized_secrets(
            sanitized_calls[-1], path=f"calls[{index}]"
        )
        if leaks:
            return None, (f"secret_leak_in_capture:{leaks[0]}",)

    for index, tool in enumerate(sanitized_tools):
        leaks = find_unsanitized_secrets(tool, path=f"tools_list[{index}]")
        if leaks:
            return None, (f"secret_leak_in_tools_list:{leaks[0]}",)

    cleaned = dict(data)
    cleaned["tools_list"] = sanitized_tools
    cleaned["calls"] = sanitized_calls
    cleaned["live"] = True
    cleaned["captured_at"] = data.get("captured_at") or datetime.now(
        timezone.utc
    ).isoformat()
    return cleaned, ()


def build_probe_bundle_from_capture(
    capture: Mapping[str, Any],
    *,
    project_ref: str,
    approved_by: str,
    workspace_id: str = "ws-live-spike",
) -> ProbeObservationBundle:
    steps = tuple(
        ProbeStepObservation(
            tool_name=str(call["tool"]),
            sanitized_arguments=dict(call.get("arguments") or {}),
            sanitized_result=(
                dict(call["result"])
                if isinstance(call.get("result"), dict)
                else (
                    {"value": call.get("result")}
                    if call.get("result") is not None
                    else None
                )
            ),
            ok=bool(call.get("ok", True)),
            error_class=call.get("error_class"),
        )
        for call in capture["calls"]
    )
    destination = str(
        capture.get("destination")
        or f"{capture['server_identity']}:{project_ref}:probe"
    )
    return ProbeObservationBundle(
        probe_id=str(capture.get("probe_id") or "live-capture-probe"),
        tool_key=str(capture["tool_key"]),
        operation=str(capture.get("operation") or "create_work_item"),
        workspace_id=workspace_id,
        project_ref=project_ref,
        destination=destination,
        client_identity=str(capture["client_identity"]),
        approved_by_user_id=approved_by,
        isolation_confirmed=True,
        steps=steps,
        evidence_kind=capture["evidence_kind"],  # type: ignore[arg-type]
        claimed_identifier=capture.get("claimed_identifier"),
        simulated=False,
        operator_attestation_note=capture.get("operator_attestation_note"),
    )


def run_live_verification(
    catalog: ExternalCapabilityCatalog,
    *,
    capture: Mapping[str, Any],
    project_ref: str,
    approved_by: str,
    workspace_id: str = "ws-live-spike",
) -> LiveVerificationResult:
    """Register live inventory, authorize probe, evaluate create (+ optional meta)."""
    reasons: list[str] = []
    tool_key = str(capture["tool_key"])
    catalog.register_from_inventory(
        tool_key=tool_key,
        server_identity=str(capture["server_identity"]),
        discovered_tools=list(capture["tools_list"]),
        explicit_mappings=dict(capture.get("explicit_mappings") or {}),
        declared_unsupported=capture.get("declared_unsupported"),
        declared_untested=capture.get("declared_untested"),
        server_version=capture.get("server_version"),
        protocol_version=capture.get("protocol_version"),
        client_identity=str(capture["client_identity"]),
        client_version=capture.get("client_version"),
    )

    create = catalog.evidence_for(tool_key, "create_work_item")
    if create is None:
        return LiveVerificationResult(
            status="FAIL",
            reasons=("create_evidence_missing_after_register",),
            tool_key=tool_key,
        )

    auth = authorize_capability_probe(
        operation="create_work_item",
        evidence=create,
        isolation_confirmed=True,
        human_approved=True,
        project_ref=project_ref,
    )
    if not auth.handoff_ok:
        return LiveVerificationResult(
            status="FAIL",
            reasons=("probe_not_authorized",) + auth.reasons,
            tool_key=tool_key,
            create_status=create.verification_status,
        )

    # Optional metadata discovery calls: any call whose tool maps to discover_*
    meta_checked: list[str] = []
    descriptor = catalog.get(tool_key)
    assert descriptor is not None
    tool_to_ops = {
        row.tool_identity: row.operation
        for row in descriptor.evidence
        if row.tool_identity
    }
    for call in capture["calls"]:
        op = tool_to_ops.get(str(call["tool"]))
        if op and op.startswith("discover_"):
            meta_checked.append(op)

    bundle = build_probe_bundle_from_capture(
        capture,
        project_ref=project_ref,
        approved_by=approved_by,
        workspace_id=workspace_id,
    )
    evaluation = evaluate_probe_bundle(bundle, baseline=create)
    reasons.extend(evaluation.reasons)
    if not evaluation.accepted or evaluation.updated_evidence is None:
        return LiveVerificationResult(
            status="FAIL",
            reasons=tuple(reasons) or ("live_probe_rejected",),
            tool_key=tool_key,
            create_status=create.verification_status,
            claimed_identifier=bundle.claimed_identifier,
            metadata_ops_checked=tuple(meta_checked),
        )

    stamped = evaluation.updated_evidence
    catalog.replace_evidence(
        tool_key,
        tuple(
            stamped if row.operation == "create_work_item" else row
            for row in descriptor.evidence
        ),
    )
    reasons.append("live_runtime_verified_stamped")
    return LiveVerificationResult(
        status="PASS",
        reasons=tuple(reasons),
        tool_key=tool_key,
        create_status=stamped.verification_status,
        claimed_identifier=bundle.claimed_identifier,
        metadata_ops_checked=tuple(meta_checked),
    )


def exit_code_for(status: LiveStatus, offline_failures: bool) -> int:
    """Map statuses to process exit codes.

    * offline failures → 1
    * live FAIL → 1
    * live BLOCKED → 2
    * otherwise → 0
    """
    if offline_failures:
        return 1
    if status == "BLOCKED":
        return 2
    if status == "FAIL":
        return 1
    return 0
