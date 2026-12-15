"""Frozen 20-case manifest contract for #608."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ALLOWED_ELIGIBILITY = frozenset({"eligible", "ineligible", "excluded", "replaced"})
ALLOWED_FREEZE = frozenset({"draft", "frozen"})
TARGET_CASE_COUNT = 20
BASELINES = frozenset({"M375", "G", "G+M375", "SG"})


class ManifestError(ValueError):
    """Raised when the case manifest violates freeze rules."""


@dataclass(frozen=True)
class CaseEntry:
    """One evaluation case in the frozen manifest."""

    case_id: str
    pair_id: str
    producer_repo: str
    consumer_repo: str
    pr_number: int
    pr_url: str
    eligibility: str
    exclusion_reason: str | None
    replacement_for: str | None
    planning_input_reconstructable: bool
    raw: dict[str, Any]


@dataclass(frozen=True)
class CaseManifest:
    """Deterministic sampling freeze artifact."""

    status: str
    pairs: tuple[dict[str, Any], ...]
    cases: tuple[CaseEntry, ...]
    sampling_window: dict[str, Any]
    exclusions: tuple[dict[str, Any], ...]
    raw: dict[str, Any]

    @property
    def eligible_cases(self) -> tuple[CaseEntry, ...]:
        return tuple(c for c in self.cases if c.eligibility == "eligible")


def _validate_case(raw: dict[str, Any]) -> CaseEntry:
    required = (
        "case_id",
        "pair_id",
        "producer_repo",
        "consumer_repo",
        "pr_number",
        "pr_url",
        "eligibility",
        "planning_input_reconstructable",
    )
    missing = [f for f in required if f not in raw]
    if missing:
        raise ManifestError(f"case missing fields: {missing}")
    eligibility = str(raw["eligibility"])
    if eligibility not in ALLOWED_ELIGIBILITY:
        raise ManifestError(f"bad eligibility: {eligibility!r}")
    if eligibility == "eligible" and not raw["planning_input_reconstructable"]:
        raise ManifestError(
            f"case {raw['case_id']!r}: eligible requires reconstructable planning input"
        )
    if eligibility == "ineligible" and raw.get("planning_input_reconstructable") is True:
        # ineligible due to other reasons is fine; if marked unreconstructable should be false
        pass
    pr_number = raw["pr_number"]
    if not isinstance(pr_number, int) or pr_number <= 0:
        raise ManifestError(f"pr_number must be positive int, got {pr_number!r}")
    return CaseEntry(
        case_id=str(raw["case_id"]),
        pair_id=str(raw["pair_id"]),
        producer_repo=str(raw["producer_repo"]),
        consumer_repo=str(raw["consumer_repo"]),
        pr_number=pr_number,
        pr_url=str(raw["pr_url"]),
        eligibility=eligibility,
        exclusion_reason=(
            str(raw["exclusion_reason"]) if raw.get("exclusion_reason") else None
        ),
        replacement_for=(
            str(raw["replacement_for"]) if raw.get("replacement_for") else None
        ),
        planning_input_reconstructable=bool(raw["planning_input_reconstructable"]),
        raw=dict(raw),
    )


def validate_manifest(raw: dict[str, Any]) -> CaseManifest:
    """Validate manifest structure and freeze invariants."""
    if not isinstance(raw, dict):
        raise ManifestError("manifest must be an object")
    status = str(raw.get("status") or "")
    if status not in ALLOWED_FREEZE:
        raise ManifestError(f"status must be one of {sorted(ALLOWED_FREEZE)}")
    pairs = raw.get("pairs")
    if not isinstance(pairs, list) or len(pairs) < 2:
        raise ManifestError("manifest requires at least two public pairs")
    cases_raw = raw.get("cases")
    if not isinstance(cases_raw, list):
        raise ManifestError("cases must be a list")
    cases = tuple(_validate_case(c) for c in cases_raw)
    eligible = [c for c in cases if c.eligibility == "eligible"]
    if status == "frozen":
        if len(eligible) != TARGET_CASE_COUNT:
            raise ManifestError(
                f"frozen manifest requires exactly {TARGET_CASE_COUNT} eligible cases, "
                f"got {len(eligible)}"
            )
        pair_ids = {c.pair_id for c in eligible}
        if len(pair_ids) < 2:
            raise ManifestError("frozen manifest must cover both pairs")
        ids = [c.case_id for c in eligible]
        if len(ids) != len(set(ids)):
            raise ManifestError("duplicate case_id in eligible set")
    exclusions = raw.get("exclusions") or []
    if not isinstance(exclusions, list):
        raise ManifestError("exclusions must be a list")
    window = raw.get("sampling_window") or {}
    if not isinstance(window, dict):
        raise ManifestError("sampling_window must be an object")
    return CaseManifest(
        status=status,
        pairs=tuple(dict(p) for p in pairs),
        cases=cases,
        sampling_window=dict(window),
        exclusions=tuple(dict(e) for e in exclusions),
        raw=dict(raw),
    )


def load_manifest(path: Path) -> CaseManifest:
    """Load and validate a manifest JSON file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_manifest(raw)


def manifest_sha256(raw: dict[str, Any]) -> str:
    """Stable hash of the manifest payload."""
    blob = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def assert_can_score(*, manifest: CaseManifest, gt_frozen: bool) -> None:
    """Refuse scoring unless manifest and GT are frozen."""
    if manifest.status != "frozen":
        raise ManifestError("cannot score: manifest not frozen")
    if len(manifest.eligible_cases) != TARGET_CASE_COUNT:
        raise ManifestError("cannot score: eligible case count mismatch")
    if not gt_frozen:
        raise ManifestError("cannot score: ground truth not frozen")
