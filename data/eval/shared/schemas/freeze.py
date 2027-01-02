"""Freeze and run-record pin contracts for #734 (PROTOCOL §14)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


ALLOWED_CONFIGS = frozenset(
    {"A", "B", "C", "D", "E", "F", "G", "H1", "H2"}
    | {f"F{i}" for i in range(1, 14)}
)
# Configs that may run without an LLM prompt (empty prompt_content_hashes OK).
PROMPTLESS_CONFIGS = frozenset({"D"})
ALLOWED_VARIANTS = frozenset({"oasdiff"})
ALLOWED_FREEZE_STATUS = frozenset({"draft", "approved"})
ALLOWED_CI_METHODS = frozenset({"cluster_bootstrap"})
DRIFT_STATUS = "corpus_hash_drift_awaiting_reapproval"

REQUIRED_PIN_FIELDS = (
    "config",
    "adapter_version",
    "dataset_sha256",
    "commit_sha",
    "working_tree_dirty",
    "model_id",
    "model_version",
    "prompt_content_hashes",
    "decoding",
    "retrieval_limit",
    "assemble_token_budget",
    "case_set_version",
    "cluster_key",
    "ci_method",
)


class FreezeContractError(ValueError):
    """Raised when freeze or run-record pins violate the contract."""


@dataclass(frozen=True)
class RunRecordPins:
    """Reproducibility pins for a scored run (LLM text not in identity)."""

    config: str
    adapter_version: str
    dataset_sha256: str
    commit_sha: str
    working_tree_dirty: bool
    model_id: str
    model_version: str
    prompt_content_hashes: dict[str, str]
    decoding: dict[str, Any]
    retrieval_limit: int
    assemble_token_budget: int
    case_set_version: str
    gt_freeze_id: str | None
    cluster_key: str
    ci_method: str
    variant: str | None
    external_tool_versions: dict[str, str]
    relationship_summary_limit: int | None
    raw: dict[str, Any]

    def identity_payload(self) -> dict[str, Any]:
        """Stable identity fields (excludes wall-clock timestamps)."""
        payload: dict[str, Any] = {
            "config": self.config,
            "adapter_version": self.adapter_version,
            "dataset_sha256": self.dataset_sha256,
            "commit_sha": self.commit_sha,
            "working_tree_dirty": self.working_tree_dirty,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "prompt_content_hashes": dict(
                sorted(self.prompt_content_hashes.items())
            ),
            "decoding": self.decoding,
            "retrieval_limit": self.retrieval_limit,
            "assemble_token_budget": self.assemble_token_budget,
            "case_set_version": self.case_set_version,
            "gt_freeze_id": self.gt_freeze_id,
            "cluster_key": self.cluster_key,
            "ci_method": self.ci_method,
            "variant": self.variant,
            "external_tool_versions": dict(
                sorted(self.external_tool_versions.items())
            ),
            "relationship_summary_limit": self.relationship_summary_limit,
        }
        return payload

    def identity_hash(self) -> str:
        payload = json.dumps(
            self.identity_payload(), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FreezeRecord:
    """Case-set / GT / statistics freeze gate record."""

    freeze_id: str
    status: str
    corpus_integrity_status: str
    case_set_version: str
    gt_freeze_id: str | None
    cluster_key: str
    ci_method: str
    pins: RunRecordPins
    raw: dict[str, Any]


def _require_nonblank_str(raw: dict[str, Any], field: str) -> str:
    if field not in raw:
        raise FreezeContractError(f"missing required pin fields: ['{field}']")
    value = raw[field]
    if value is None:
        raise FreezeContractError(f"{field} must not be null")
    if not isinstance(value, str):
        raise FreezeContractError(f"{field} must be a string")
    text = value.strip()
    if not text:
        raise FreezeContractError(f"{field} must be a non-empty string")
    return text


def validate_run_record_pins(raw: dict[str, Any]) -> RunRecordPins:
    """Validate reproducibility pins; fail closed on missing/null/blank fields."""
    if not isinstance(raw, dict):
        raise FreezeContractError("pins must be an object")
    missing = [f for f in REQUIRED_PIN_FIELDS if f not in raw]
    if missing:
        raise FreezeContractError(f"missing required pin fields: {missing}")

    config = _require_nonblank_str(raw, "config")
    if config not in ALLOWED_CONFIGS:
        raise FreezeContractError(
            f"config must be one of {sorted(ALLOWED_CONFIGS)}; got {config!r}"
        )

    adapter_version = _require_nonblank_str(raw, "adapter_version")
    dataset_sha256 = _require_nonblank_str(raw, "dataset_sha256")
    commit_sha = _require_nonblank_str(raw, "commit_sha")
    model_id = _require_nonblank_str(raw, "model_id")
    model_version = _require_nonblank_str(raw, "model_version")
    case_set_version = _require_nonblank_str(raw, "case_set_version")
    cluster_key = _require_nonblank_str(raw, "cluster_key")
    ci_method = _require_nonblank_str(raw, "ci_method")

    if "working_tree_dirty" not in raw or raw["working_tree_dirty"] is None:
        raise FreezeContractError("working_tree_dirty must be a boolean")
    if not isinstance(raw["working_tree_dirty"], bool):
        raise FreezeContractError("working_tree_dirty must be a boolean")

    hashes = raw["prompt_content_hashes"]
    if not isinstance(hashes, dict):
        raise FreezeContractError("prompt_content_hashes must be an object")
    if not hashes and config not in PROMPTLESS_CONFIGS:
        raise FreezeContractError(
            "prompt_content_hashes must be a non-empty object "
            f"(empty allowed only for promptless configs {sorted(PROMPTLESS_CONFIGS)})"
        )
    for key, value in hashes.items():
        if not isinstance(key, str) or not isinstance(value, str) or not value:
            raise FreezeContractError(
                "prompt_content_hashes entries must be non-empty strings"
            )

    decoding = raw["decoding"]
    if not isinstance(decoding, dict):
        raise FreezeContractError("decoding must be an object")

    if ci_method not in ALLOWED_CI_METHODS:
        raise FreezeContractError(
            f"ci_method must be one of {sorted(ALLOWED_CI_METHODS)}"
        )

    if raw["retrieval_limit"] is None:
        raise FreezeContractError("retrieval_limit must not be null")
    if raw["assemble_token_budget"] is None:
        raise FreezeContractError("assemble_token_budget must not be null")

    gt_freeze_id = raw.get("gt_freeze_id")
    if gt_freeze_id is not None:
        if not isinstance(gt_freeze_id, str) or not gt_freeze_id.strip():
            raise FreezeContractError(
                "gt_freeze_id must be a non-empty string when set"
            )
        gt_freeze_id = gt_freeze_id.strip()

    variant_raw = raw.get("variant")
    variant: str | None
    if variant_raw is None or variant_raw == "":
        variant = None
    else:
        variant = str(variant_raw)
        if config != "G":
            raise FreezeContractError(
                "variant is only allowed for config G "
                f"(got config={config!r}, variant={variant!r})"
            )
        if variant not in ALLOWED_VARIANTS:
            raise FreezeContractError(
                f"variant must be one of {sorted(ALLOWED_VARIANTS)} or absent; "
                f"got {variant!r}"
            )

    tool_versions_raw = raw.get("external_tool_versions", {})
    if tool_versions_raw is None:
        tool_versions_raw = {}
    if not isinstance(tool_versions_raw, dict):
        raise FreezeContractError("external_tool_versions must be an object")
    external_tool_versions: dict[str, str] = {}
    for key, value in tool_versions_raw.items():
        if not isinstance(key, str) or not key:
            raise FreezeContractError(
                "external_tool_versions keys must be non-empty strings"
            )
        if not isinstance(value, str) or not value.strip():
            raise FreezeContractError(
                "external_tool_versions values must be non-empty strings"
            )
        external_tool_versions[key] = value

    relationship_summary_limit: int | None = None
    if "relationship_summary_limit" in raw and raw["relationship_summary_limit"] is not None:
        try:
            relationship_summary_limit = int(raw["relationship_summary_limit"])
        except (TypeError, ValueError) as exc:
            raise FreezeContractError(
                "relationship_summary_limit must be a non-negative integer"
            ) from exc
        if relationship_summary_limit < 0:
            raise FreezeContractError(
                "relationship_summary_limit must be a non-negative integer"
            )

    return RunRecordPins(
        config=config,
        adapter_version=adapter_version,
        dataset_sha256=dataset_sha256,
        commit_sha=commit_sha,
        working_tree_dirty=raw["working_tree_dirty"],
        model_id=model_id,
        model_version=model_version,
        prompt_content_hashes={str(k): str(v) for k, v in hashes.items()},
        decoding=dict(decoding),
        retrieval_limit=int(raw["retrieval_limit"]),
        assemble_token_budget=int(raw["assemble_token_budget"]),
        case_set_version=case_set_version,
        gt_freeze_id=gt_freeze_id,
        cluster_key=cluster_key,
        ci_method=ci_method,
        variant=variant,
        external_tool_versions=external_tool_versions,
        relationship_summary_limit=relationship_summary_limit,
        raw=raw,
    )


def validate_freeze_record(raw: dict[str, Any]) -> FreezeRecord:
    """Validate a freeze record; drift blocks approved status."""
    if not isinstance(raw, dict):
        raise FreezeContractError("freeze record must be an object")
    required = (
        "freeze_id",
        "status",
        "corpus_integrity_status",
        "case_set_version",
        "cluster_key",
        "ci_method",
        "pins",
    )
    missing = [f for f in required if f not in raw or raw[f] in (None, "")]
    if missing:
        raise FreezeContractError(f"missing required freeze fields: {missing}")

    status = str(raw["status"])
    if status not in ALLOWED_FREEZE_STATUS:
        raise FreezeContractError(
            f"status must be one of {sorted(ALLOWED_FREEZE_STATUS)}"
        )

    corpus_status = str(raw["corpus_integrity_status"])
    if status == "approved" and corpus_status == DRIFT_STATUS:
        raise FreezeContractError(
            "approved freeze blocked while corpus is awaiting reapproval "
            f"({DRIFT_STATUS})"
        )
    if status == "approved" and corpus_status != "approved":
        raise FreezeContractError(
            "approved freeze requires corpus_integrity_status=approved"
        )

    ci_method = str(raw["ci_method"])
    if ci_method not in ALLOWED_CI_METHODS:
        raise FreezeContractError(
            f"ci_method must be one of {sorted(ALLOWED_CI_METHODS)}"
        )

    pins = validate_run_record_pins(raw["pins"])
    gt_freeze_id = raw.get("gt_freeze_id")
    if gt_freeze_id is not None:
        if not isinstance(gt_freeze_id, str) or not gt_freeze_id.strip():
            raise FreezeContractError(
                "gt_freeze_id must be a non-empty string when set"
            )
        gt_freeze_id = gt_freeze_id.strip()

    case_set_version = str(raw["case_set_version"]).strip()
    cluster_key = str(raw["cluster_key"]).strip()
    if not case_set_version or not cluster_key:
        raise FreezeContractError(
            "case_set_version and cluster_key must be non-empty"
        )

    if status == "approved":
        if not gt_freeze_id:
            raise FreezeContractError(
                "approved freeze requires gt_freeze_id"
            )
        if pins.working_tree_dirty:
            raise FreezeContractError(
                "approved freeze requires working_tree_dirty=false"
            )
        if pins.gt_freeze_id != gt_freeze_id:
            raise FreezeContractError(
                "approved freeze gt_freeze_id must match pins.gt_freeze_id"
            )
        if pins.case_set_version != case_set_version:
            raise FreezeContractError(
                "approved freeze case_set_version must match pins.case_set_version"
            )
        if pins.cluster_key != cluster_key:
            raise FreezeContractError(
                "approved freeze cluster_key must match pins.cluster_key"
            )
        if pins.ci_method != ci_method:
            raise FreezeContractError(
                "approved freeze ci_method must match pins.ci_method"
            )

    return FreezeRecord(
        freeze_id=str(raw["freeze_id"]),
        status=status,
        corpus_integrity_status=corpus_status,
        case_set_version=case_set_version,
        gt_freeze_id=gt_freeze_id,
        cluster_key=cluster_key,
        ci_method=ci_method,
        pins=pins,
        raw=raw,
    )
