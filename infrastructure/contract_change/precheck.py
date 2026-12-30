"""Version and shape precheck before the oasdiff engine (ADR 0021 D8/D9.1)."""

from __future__ import annotations

import re

from infrastructure.contract_change.opaque import load_document

_SUPPORTED_OPENAPI = re.compile(r"^3\.(0|1)\.\d+$")


def precheck_document(raw: bytes) -> tuple[str | None, str]:
    """Return ``(code, detail)``. ``code`` is None when the document may be diffed."""
    try:
        doc = load_document(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        return "parse_error", str(exc)[:200]
    if not isinstance(doc, dict) or not doc:
        return "invalid_spec", "top-level document is not a non-empty object"
    if "swagger" in doc:
        return "conversion_required", f"swagger {doc.get('swagger')!r} needs conversion"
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
    elif not any(
        isinstance(doc.get(key), dict) for key in ("paths", "webhooks", "components")
    ):
        return "invalid_spec", "openapi 3.1 requires paths, webhooks or components"
    return None, "ok"
