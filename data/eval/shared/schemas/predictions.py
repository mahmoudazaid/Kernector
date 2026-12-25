"""Structured Config A impact predictions (scoring-compatible)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.schemas.cases import (
    ALLOWED_IMPACT_KINDS,
    CORE_DIMENSIONS,
    KIND_TO_DIMENSION,
)
from shared.schemas.freeze import ALLOWED_VARIANTS


class PredictionContractError(ValueError):
    """Raised when an impact prediction is malformed."""


ALLOWED_CONFIGS = frozenset(
    {"A", "B", "C", "D", "E", "F", "G", "H1", "H2"}
    | {f"F{i}" for i in range(1, 14)}
)

# Fixed pre-run out-of-scope allowlist for every allowed config. Empty means
# no dimension may be declared out of scope until a scope is agreed.
CONFIG_OUT_OF_SCOPE_DIMENSIONS: dict[str, frozenset[str]] = {
    config: frozenset() for config in ALLOWED_CONFIGS
}


@dataclass(frozen=True)
class PredictedImpact:
    """One confirmed predicted impact with citations."""

    kind: str
    target_id: str
    evidence_refs: tuple[str, ...]
    confidence: float | None


@dataclass(frozen=True)
class ImpactPrediction:
    """Validated prediction payload for a single harness config."""

    case_id: str
    config: str
    adapter_version: str
    pins: dict[str, Any]
    impacts: tuple[PredictedImpact, ...]
    abstained_dimensions: tuple[str, ...]
    unsupported_dimensions: tuple[str, ...]
    out_of_scope_dimensions: tuple[str, ...]
    no_impact: bool
    product_gaps: tuple[str, ...]
    raw: dict[str, Any]


def validate_prediction(raw: dict[str, Any]) -> ImpactPrediction:
    """Validate prediction shape; empty impacts require no_impact or abstention."""
    if not isinstance(raw, dict):
        raise PredictionContractError("prediction must be an object")
    required = (
        "case_id",
        "config",
        "adapter_version",
        "pins",
        "impacts",
        "abstained_dimensions",
        "unsupported_dimensions",
        "no_impact",
        "product_gaps",
    )
    missing = [f for f in required if f not in raw]
    if missing:
        raise PredictionContractError(f"missing required fields: {missing}")

    config = str(raw["config"])
    if config not in ALLOWED_CONFIGS:
        raise PredictionContractError(
            f"config must be one of {sorted(ALLOWED_CONFIGS)}; got {config!r}"
        )

    if not isinstance(raw["pins"], dict):
        raise PredictionContractError("pins must be an object")
    pins_config = raw["pins"].get("config")
    if pins_config is not None and str(pins_config) != config:
        raise PredictionContractError(
            f"pins.config {pins_config!r} must match config {config!r}"
        )
    pins_variant = raw["pins"].get("variant")
    if pins_variant is not None and str(pins_variant) != "":
        if config != "G":
            raise PredictionContractError(
                "pins.variant is only allowed for config G"
            )
        if str(pins_variant) not in ALLOWED_VARIANTS:
            raise PredictionContractError(
                f"pins.variant must be one of {sorted(ALLOWED_VARIANTS)}; "
                f"got {pins_variant!r}"
            )

    impacts_raw = raw["impacts"]
    if not isinstance(impacts_raw, list):
        raise PredictionContractError("impacts must be a list")

    no_impact = raw["no_impact"] is True
    abstained = _dims(raw["abstained_dimensions"], "abstained_dimensions")
    unsupported = _dims(raw["unsupported_dimensions"], "unsupported_dimensions")
    out_of_scope = _dims(
        raw.get("out_of_scope_dimensions", []),
        "out_of_scope_dimensions",
    )
    if config not in CONFIG_OUT_OF_SCOPE_DIMENSIONS:
        raise PredictionContractError(
            f"config {config!r} missing CONFIG_OUT_OF_SCOPE_DIMENSIONS entry"
        )
    allowed_oos = CONFIG_OUT_OF_SCOPE_DIMENSIONS[config]
    undeclared = set(out_of_scope) - allowed_oos
    if undeclared:
        raise PredictionContractError(
            f"config {config!r} out_of_scope_dimensions not in allowlist "
            f"{sorted(allowed_oos)}: {sorted(undeclared)}"
        )
    overlap = (set(abstained) | set(unsupported)) & set(out_of_scope)
    if overlap:
        raise PredictionContractError(
            "out_of_scope_dimensions must not overlap abstained/unsupported: "
            f"{sorted(overlap)}"
        )
    gaps = raw["product_gaps"]
    if not isinstance(gaps, list):
        raise PredictionContractError("product_gaps must be a list")

    if no_impact and len(impacts_raw) > 0:
        raise PredictionContractError("no_impact=true requires empty impacts")

    if (
        len(impacts_raw) == 0
        and not no_impact
        and not abstained
        and not unsupported
        and not out_of_scope
    ):
        raise PredictionContractError(
            "empty impacts require no_impact, abstained_dimensions, "
            "unsupported_dimensions, or out_of_scope_dimensions"
        )

    impacts: list[PredictedImpact] = []
    for item in impacts_raw:
        if not isinstance(item, dict):
            raise PredictionContractError("each impact must be an object")
        kind = item.get("kind")
        if kind not in ALLOWED_IMPACT_KINDS:
            raise PredictionContractError(f"unknown impact kind: {kind!r}")
        target_id = item.get("target_id")
        if not target_id:
            raise PredictionContractError("impact.target_id is required")
        refs = item.get("evidence_refs")
        if not isinstance(refs, list) or not refs:
            raise PredictionContractError(
                "confirmed impacts require non-empty evidence_refs"
            )
        confidence = item.get("confidence")
        if confidence is not None:
            confidence = float(confidence)
        impacts.append(
            PredictedImpact(
                kind=str(kind),
                target_id=str(target_id),
                evidence_refs=tuple(str(r) for r in refs),
                confidence=confidence,
            )
        )

    impact_dims = {
        KIND_TO_DIMENSION[impact.kind]
        for impact in impacts
        if impact.kind in KIND_TO_DIMENSION
    }
    abstain_overlap = impact_dims & set(abstained)
    if abstain_overlap:
        raise PredictionContractError(
            "abstained_dimensions must not overlap impact kinds: "
            f"{sorted(abstain_overlap)}"
        )
    unsupported_overlap = impact_dims & set(unsupported)
    if unsupported_overlap:
        raise PredictionContractError(
            "unsupported_dimensions must not overlap impact kinds: "
            f"{sorted(unsupported_overlap)}"
        )
    oos_overlap = impact_dims & set(out_of_scope)
    if oos_overlap:
        raise PredictionContractError(
            "out_of_scope_dimensions must not overlap impact kinds: "
            f"{sorted(oos_overlap)}"
        )

    return ImpactPrediction(
        case_id=str(raw["case_id"]),
        config=config,
        adapter_version=str(raw["adapter_version"]),
        pins=dict(raw["pins"]),
        impacts=tuple(impacts),
        abstained_dimensions=abstained,
        unsupported_dimensions=unsupported,
        out_of_scope_dimensions=out_of_scope,
        no_impact=no_impact,
        product_gaps=tuple(str(g) for g in gaps),
        raw=raw,
    )


def _dims(value: Any, field: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise PredictionContractError(f"{field} must be a list")
    out: list[str] = []
    for dim in value:
        if dim not in CORE_DIMENSIONS:
            raise PredictionContractError(f"unknown dimension in {field}: {dim!r}")
        out.append(str(dim))
    return tuple(out)
