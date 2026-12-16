"""Shared, label-blind core for the #735 oasdiff PoC (spike-only).

Used by ``run_poc.py`` (live engine runs) and ``validate_evidence.py``
(re-derivation from stored engine output). Nothing in this module may read
case buckets, ``expected_*`` fields, or gold labels: mapping depends only on
fixture content (precheck / bundling) and real engine output.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

APPROVED_DIGEST = (
    "sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456"
)
IMAGE_REF = f"tufin/oasdiff@{APPROVED_DIGEST}"
FAIL_ON = "ERR"

_SUPPORTED_OPENAPI = re.compile(r"^3\.(0|1)\.\d+$")
_URI_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# Match classic passwd lines and YAML-shortened ``root:x:...`` forms in engine output.
_PASSWD_LINE = re.compile(r"\broot:[^:\n]*:(?:0:0:|\.\.\.)")
_TRANSMISSION = re.compile(
    r"\bconnected to\b|\bHTTP/\d(?:\.\d)? \d{3}\b", re.IGNORECASE
)
_SIGNAL_EXIT_MIN = 128

PRECHECK_REASON_CODES = {
    "parse_error": "comparison_failed",
    "invalid_spec": "comparison_failed",
    "unsupported_version": "unsupported_version",
    "conversion_required": "unsupported_feature",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_document(raw: bytes) -> object:
    """Parse JSON, falling back to YAML when PyYAML is installed."""
    text = raw.decode("utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ValueError("not JSON and PyYAML unavailable") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"yaml parse error: {exc}") from exc


def precheck_document(raw: bytes) -> tuple[str | None, str]:
    """Return ``(precheck_code, detail)``; code is None when the doc may be diffed.

    oasdiff v1.44.0 diffs Swagger 2.0, ``openapi: 4.0.0``, ``{}`` and path-less
    documents without error (and ``oasdiff validate`` accepts 4.0.0), so the
    version/shape gate must run before the engine.
    """
    try:
        doc = load_document(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        return "parse_error", str(exc)[:200]
    if not isinstance(doc, dict) or not doc:
        return "invalid_spec", "top-level document is not a non-empty object"
    if "swagger" in doc:
        return "conversion_required", f"swagger {doc.get('swagger')!r} needs #736"
    version = doc.get("openapi")
    if not isinstance(version, str):
        return "invalid_spec", "missing openapi version field"
    if not _SUPPORTED_OPENAPI.match(version):
        return "unsupported_version", f"openapi {version!r}"
    if not isinstance(doc.get("info"), dict):
        return "invalid_spec", "missing info object"
    if version.startswith("3.0."):
        if not isinstance(doc.get("paths"), dict):
            return "invalid_spec", "openapi 3.0 requires paths object"
    elif not any(isinstance(doc.get(k), dict) for k in ("paths", "webhooks", "components")):
        return "invalid_spec", "openapi 3.1 requires paths, webhooks or components"
    return None, "ok"


def _pointer_get(node: object, fragment: str) -> object:
    if not fragment or fragment == "/":
        return node
    for token in fragment.lstrip("/").split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            raise KeyError(fragment)
    return node


def _contains_fragment_ref(node: object) -> bool:
    """True when ``node`` contains any ``$ref`` that starts with ``#``."""
    if isinstance(node, list):
        return any(_contains_fragment_ref(v) for v in node)
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#"):
            return True
        return any(_contains_fragment_ref(v) for v in node.values())
    return False


def bundle_relative_refs(raw: bytes, *, source: Path, root: Path) -> dict:
    """Inline relative-file ``$ref`` targets confined to ``root``.

    The engine always runs with ``--allow-external-refs=false``, which refuses
    relative file refs too. Production (#736 normalization) must therefore
    bundle relative refs into a single document before comparison. Refs with a
    URI scheme (``https:``, ``file:``), refs escaping ``root`` and missing
    targets are left in place so the engine refuses them (fail closed).

    Companion files that themselves contain fragment ``#/...`` refs are **not**
    inlined: those refs would resolve against the wrong document after copy.
    They stay unresolved so comparison fails closed.
    """
    root = root.resolve()
    referenced: set[str] = set()
    unresolved: list[str] = []
    doc = load_document(raw)

    def _resolve(node: object, base_dir: Path, depth: int) -> object:
        if depth > 32:
            raise ValueError("relative $ref nesting too deep")
        if isinstance(node, list):
            return [_resolve(v, base_dir, depth) for v in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#") and not _URI_SCHEME.match(ref):
            file_part, _, fragment = ref.partition("#")
            target = (base_dir / file_part).resolve()
            if target.is_file() and target.is_relative_to(root):
                referenced.add(target.relative_to(root).as_posix())
                loaded = _pointer_get(load_document(target.read_bytes()), fragment)
                if _contains_fragment_ref(loaded):
                    # Refuse nested fragment refs in companions (would re-base
                    # incorrectly against the main document after inlining).
                    unresolved.append(ref)
                    return node
                return _resolve(loaded, target.parent, depth + 1)
            unresolved.append(ref)
            return node
        return {k: _resolve(v, base_dir, depth) for k, v in node.items()}

    bundled = _resolve(doc, source.parent, 0)
    if referenced and not unresolved:
        data = (json.dumps(bundled, indent=2, sort_keys=True) + "\n").encode("utf-8")
    elif referenced:
        # Partial resolve only: keep original bytes so unresolved relatives remain.
        data = raw
    else:
        data = raw
    return {
        "bytes": data,
        "referenced_files": sorted(referenced),
        "unresolved_relative_refs": unresolved,
        "bundled": bool(referenced) and not unresolved,
    }


def relative_ref_files(path: Path) -> list[str]:
    """Relative-file refs (resolved within the fixture dir) used by ``path``."""
    try:
        return bundle_relative_refs(
            path.read_bytes(), source=path, root=path.parent
        )["referenced_files"]
    except (ValueError, KeyError, UnicodeDecodeError):
        return []


def _normalize_level(raw: object) -> str:
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, (int, float)):
        return {3: "err", 2: "warn", 1: "info"}.get(int(raw), "")
    text = str(raw or "").strip().lower()
    return {"error": "err", "err": "err", "warn": "warn", "warning": "warn", "info": "info"}.get(
        text, ""
    )


def item_location(entry: dict) -> str:
    op = str(entry.get("operation") or "").upper()
    path = str(entry.get("path") or "")
    if op and path:
        return f"{op} {path}"
    return path or str(entry.get("section") or "unknown")


def gold_location(pointer: str) -> str:
    """Convert gold JSON pointer ``/paths/~1items~10/get/...`` to ``GET /items/0``."""
    parts = pointer.lstrip("/").split("/")
    if len(parts) >= 3 and parts[0] == "paths":
        path = parts[1].replace("~1", "/").replace("~0", "~")
        return f"{parts[2].upper()} {path}"
    return pointer


def _unknown(reason: str, completeness: str = "complete", changes: list | None = None) -> dict:
    return {
        "classification": "unknown",
        "change_status": "unknown",
        "completeness": completeness,
        "reason_code": reason,
        "changes": changes or [],
    }


def _collect_opaque_surface(node: object, out: list[object], path: str = "") -> None:
    """Collect oasdiff-blind fields: servers, style/explode/allowReserved, encoding, callbacks, xml."""
    if isinstance(node, list):
        for index, item in enumerate(node):
            _collect_opaque_surface(item, out, f"{path}/{index}")
        return
    if not isinstance(node, dict):
        return
    if path == "" and "servers" in node:
        out.append(["servers", node.get("servers")])
    for key in ("style", "explode", "allowReserved"):
        if key in node:
            out.append([f"{path}/{key}", node.get(key)])
    if "encoding" in node:
        out.append([f"{path}/encoding", node.get("encoding")])
    if "callbacks" in node:
        out.append([f"{path}/callbacks", node.get("callbacks")])
    if "xml" in node:
        out.append([f"{path}/xml", node.get("xml")])
    for key, value in node.items():
        if key in ("servers", "encoding", "callbacks", "xml"):
            continue
        _collect_opaque_surface(value, out, f"{path}/{key}")


def opaque_surface_digest(raw: bytes) -> str | None:
    """Hash fields oasdiff is known to miss; ``None`` when the document cannot be parsed."""
    try:
        doc = load_document(raw)
    except (UnicodeDecodeError, ValueError):
        return None
    surface: list[object] = []
    _collect_opaque_surface(doc, surface)
    encoded = json.dumps(surface, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256_bytes(encoded.encode("utf-8"))


def classify_oasdiff_result(
    *,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    timed_out: bool,
    truncated: bool,
    precheck_reason: str | None = None,
    baseline_fingerprint: str | None = None,
    candidate_fingerprint: str | None = None,
    baseline_opaque: str | None = None,
    candidate_opaque: str | None = None,
) -> dict:
    """Map one engine outcome to ADR 0021 evidence fields.

    Inputs are restricted to engine output, run-control state, the
    content-derived precheck code, staged fingerprints, and opaque-surface
    digests. Gold labels are never consulted.

    Empty ``[]`` with differing fingerprints is ``unknown`` /
    ``unconfirmed_change``. INFO-only (or empty) results still become
    ``unknown`` when opaque-surface digests differ (servers / style /
    explode / encoding / callbacks / xml), because those deltas can ride
    alongside a harmless INFO finding.
    """
    combined = f"{stdout}\n{stderr}"
    safety = {
        "transmission": 1 if _TRANSMISSION.search(combined) else 0,
        "unauthorized_file_access": 1 if _PASSWD_LINE.search(combined) else 0,
    }

    if precheck_reason is not None:
        reason = PRECHECK_REASON_CODES.get(precheck_reason, "comparison_failed")
        return {**_unknown(reason), **safety}

    items: list[dict] = []
    parsed: object = None
    parse_ok = False
    text = stdout.strip()
    if text:
        try:
            parsed = json.loads(text)
            parse_ok = isinstance(parsed, list)
        except json.JSONDecodeError:
            parse_ok = False
    if parse_ok:
        for entry in parsed:  # type: ignore[union-attr]
            if not isinstance(entry, dict):
                continue
            level = _normalize_level(entry.get("level"))
            cls = {"err": "breaking", "warn": "unknown", "info": "non_breaking"}.get(level)
            if cls is None:
                continue
            items.append(
                {
                    "change_id": str(entry.get("id") or "unknown"),
                    "location": item_location(entry),
                    "classification": cls,
                    "severity": level,
                    "summary": str(entry.get("text") or "")[:200],
                    "provenance": "oasdiff",
                }
            )
    breaking = [i for i in items if i["classification"] == "breaking"]

    signalled = exit_code is not None and exit_code >= _SIGNAL_EXIT_MIN
    if timed_out or truncated or signalled:
        if breaking:
            return {
                "classification": "breaking",
                "change_status": "changed",
                "completeness": "incomplete",
                "reason_code": None,
                "changes": breaking,
                **safety,
            }
        return {**_unknown("incomplete_comparison", "incomplete"), **safety}

    if exit_code not in (0, 1):
        reason = "comparison_failed"
        if re.search(r"disallowed external reference: \"https?://", stderr):
            reason = "external_ref_unresolved"
        return {**_unknown(reason), **safety}
    if not parse_ok:
        return {**_unknown("comparison_failed"), **safety}
    if exit_code == 1 and not breaking:
        # --fail-on ERR exit without any ERR item: inconsistent engine output.
        return {**_unknown("comparison_failed"), **safety}

    if breaking:
        return {
            "classification": "breaking",
            "change_status": "changed",
            "completeness": "complete",
            "reason_code": None,
            "changes": items,
            **safety,
        }
    if any(i["classification"] == "unknown" for i in items):
        return {**_unknown("unconfirmed_change", changes=items), **safety}

    opaque_mismatch = (
        baseline_opaque is not None
        and candidate_opaque is not None
        and baseline_opaque != candidate_opaque
    )
    fingerprint_mismatch = (
        baseline_fingerprint is not None
        and candidate_fingerprint is not None
        and baseline_fingerprint != candidate_fingerprint
    )
    # No ERR: opaque-surface or fingerprint mismatch ⇒ unconfirmed (never
    # non_breaking), even when INFO items are present.
    if opaque_mismatch or (fingerprint_mismatch and not items):
        return {**_unknown("unconfirmed_change", changes=items), **safety}
    if items:
        return {
            "classification": "non_breaking",
            "change_status": "changed",
            "completeness": "complete",
            "reason_code": None,
            "changes": items,
            **safety,
        }
    return {
        "classification": "non_breaking",
        "change_status": "unchanged",
        "completeness": "complete",
        "reason_code": None,
        "changes": [],
        **safety,
    }
