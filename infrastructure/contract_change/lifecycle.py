"""Prepare engine input copies that restore lifecycle-silenced findings.

oasdiff hides findings on ``draft``/``alpha`` operations and on deprecated
operations removed after ``x-sunset``. Opaque and coverage detectors still
read the original normalized bytes.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from infrastructure.contract_change.opaque import load_document
from infrastructure.contract_change.pairing import (
    AmbiguousPairing,
    pair_map_keys,
    path_template_key,
)

_OPS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)


def engine_compare_copies(baseline_raw: bytes, candidate_raw: bytes) -> tuple[bytes, bytes]:
    """Return engine-only copies with lifecycle silencers removed.

    Args:
        baseline_raw (bytes): Original baseline normalized bytes.
        candidate_raw (bytes): Original candidate normalized bytes.

    Returns:
        tuple[bytes, bytes]: Copies for the engine. Original bytes are
        returned unchanged when a document cannot be parsed.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return baseline_raw, candidate_raw
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return baseline_raw, candidate_raw
    left = json.loads(json.dumps(baseline))
    right = json.loads(json.dumps(candidate))
    _strip_stability(left)
    _strip_stability(right)
    _strip_past_sunset_on_removed_operations(left, right)
    _strip_past_sunset_on_removed_operations(right, left)
    return _dump(left), _dump(right)


def schema_contract_differs(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """Return whether OpenAPI version or JSON Schema dialect changed.

    Args:
        baseline_raw (bytes): Baseline normalized bytes.
        candidate_raw (bytes): Candidate normalized bytes.

    Returns:
        bool: True when version or dialect differ, or either document cannot
        be parsed.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return True
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return True
    return (
        baseline.get("openapi") != candidate.get("openapi")
        or baseline.get("swagger") != candidate.get("swagger")
        or baseline.get("jsonSchemaDialect") != candidate.get("jsonSchemaDialect")
    )


def _dump(document: dict) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _strip_stability(node: object) -> None:
    if isinstance(node, dict):
        node.pop("x-stability-level", None)
        for value in node.values():
            _strip_stability(value)
    elif isinstance(node, list):
        for item in node:
            _strip_stability(item)


def _strip_past_sunset_on_removed_operations(source: dict, other: dict) -> None:
    source_paths = source.get("paths") if isinstance(source.get("paths"), dict) else {}
    other_paths = other.get("paths") if isinstance(other.get("paths"), dict) else {}
    try:
        shared, removed, _added = pair_map_keys(
            source_paths, other_paths, path_template_key
        )
    except AmbiguousPairing:
        return
    paired = {left: right for left, right in shared}
    for path in removed:
        item = source_paths.get(path)
        if isinstance(item, dict):
            _strip_past_sunset(item)
            for op in _OPS:
                operation = item.get(op)
                if isinstance(operation, dict):
                    _strip_past_sunset(operation)
    for left_path, right_path in paired.items():
        left_item = source_paths.get(left_path)
        right_item = other_paths.get(right_path)
        if not isinstance(left_item, dict) or not isinstance(right_item, dict):
            continue
        for op in _OPS:
            if op in left_item and op not in right_item and isinstance(left_item[op], dict):
                _strip_past_sunset(left_item[op])


def _strip_past_sunset(node: dict) -> None:
    sunset = node.get("x-sunset")
    if sunset is None:
        return
    if _sunset_passed(sunset):
        node.pop("x-sunset", None)
        node.pop("deprecated", None)


def _sunset_passed(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    text = value.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text) <= datetime.now(timezone.utc).date()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed <= datetime.now(timezone.utc)
    except ValueError:
        return True
