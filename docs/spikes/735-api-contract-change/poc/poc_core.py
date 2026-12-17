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


# Text/metadata ignored when comparing shared residual surfaces.
_TEXT_ONLY_KEYS = frozenset(
    {
        "description",
        "summary",
        "title",
        "example",
        "examples",
        "externalDocs",
        "tags",
        "deprecated",
    }
)
# Name-keyed maps on objects (not on free-form property names).
_MAP_CONTAINERS = frozenset(
    {
        "paths",
        "properties",
        "schemas",
        "headers",
        "securitySchemes",
        "definitions",
        "webhooks",
        "responses",
        "requestBodies",
    }
)
_PATH_OPERATIONS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)
# Fields oasdiff generally covers. Reverse allowlist: anything else on a shared
# element is residual. Covered *leaves* are ignored; we only walk covered
# containers to find nested residual fields.
_OASDIFF_CHECKED_KEYS = frozenset(
    {
        "openapi",
        "swagger",
        "info",
        "jsonSchemaDialect",
        "version",
        "contact",
        "license",
        "termsOfService",
        "type",
        "format",
        "required",
        "items",
        "additionalProperties",
        "allOf",
        "oneOf",
        "anyOf",
        "enum",
        "default",
        "nullable",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minProperties",
        "maxProperties",
        "requestBody",
        "responses",
        "schema",
        "security",
        "operationId",
        "name",
        "in",
        "$ref",
        "ref",
        "parameters",
        "components",
        *_MAP_CONTAINERS,
        *_PATH_OPERATIONS,
    }
)


# oasdiff reports these on a parameter's root schema but never below it.
_SCHEMA_LIMITS = frozenset(
    {
        "default",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minProperties",
        "maxProperties",
    }
)


def _param_key(param: object) -> tuple[str, str] | None:
    if not isinstance(param, dict):
        return None
    name = param.get("name")
    location = param.get("in")
    if isinstance(name, str) and isinstance(location, str):
        return (location, name)
    return None


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _is_param_list(node: object) -> bool:
    if not isinstance(node, list) or not node:
        return False
    return all(
        isinstance(item, dict)
        and (("in" in item and "name" in item) or "$ref" in item)
        for item in node
    )


def _looks_like_parameter(node: object) -> bool:
    return isinstance(node, dict) and "in" in node and "name" in node


def _resolve_local_component_ref(node: object, root: object | None) -> object:
    """Resolve ``#/components/<group>/<name>`` against ``root`` when possible."""
    if not isinstance(node, dict) or root is None or not isinstance(root, dict):
        return node
    ref = node.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/components/"):
        return node
    parts = ref[2:].split("/")  # components / group / name ...
    if len(parts) < 3 or parts[0] != "components":
        return node
    cursor: object = root
    for part in parts:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(cursor, dict) or part not in cursor:
            return node
        cursor = cursor[part]
    return cursor if isinstance(cursor, dict) else node


def _siblings(node: dict) -> dict:
    """Keywords written next to ``$ref`` (they apply in OpenAPI 3.1)."""
    return {
        key: value
        for key, value in node.items()
        if key != "$ref" and key not in _TEXT_ONLY_KEYS and not str(key).startswith("x-")
    }


def _deref(node: object, root: object | None) -> object:
    """Follow local component refs to the end, keeping sibling keywords."""
    seen: set[str] = set()
    while isinstance(node, dict) and isinstance(node.get("$ref"), str):
        if node["$ref"] in seen:
            break
        seen.add(node["$ref"])
        target = _resolve_local_component_ref(node, root)
        if target is node or not isinstance(target, dict):
            break
        node = {**target, **_siblings(node)}
    return node


def _pair_members(left: list, right: list) -> list[tuple[object, object]]:
    """Pair oneOf/anyOf/allOf members: equal ones first, the rest by position."""
    rest_right = list(right)
    rest_left = []
    for member in left:
        match = next(
            (i for i, r in enumerate(rest_right) if _canonical(r) == _canonical(member)),
            None,
        )
        if match is None:
            rest_left.append(member)
        else:
            rest_right.pop(match)
    return list(zip(rest_left, rest_right))


def _nested_limits_differ(left: object, right: object, *, nested: bool = False) -> bool:
    """Limits below a parameter's root schema (both sides already expanded)."""
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    if nested and any(left.get(key) != right.get(key) for key in _SCHEMA_LIMITS):
        return True
    pairs = [(left.get(key), right.get(key)) for key in ("items", "additionalProperties")]
    left_props, right_props = left.get("properties"), right.get("properties")
    if isinstance(left_props, dict) and isinstance(right_props, dict):
        pairs += [(left_props[n], right_props[n]) for n in set(left_props) & set(right_props)]
    for key in ("allOf", "oneOf", "anyOf"):
        if isinstance(left.get(key), list) and isinstance(right.get(key), list):
            pairs += _pair_members(left[key], right[key])
    return any(_nested_limits_differ(a, b, nested=True) for a, b in pairs)


def _param_map(params: object, root: object | None) -> dict[tuple[str, str], object]:
    out: dict[tuple[str, str], object] = {}
    if not isinstance(params, list):
        return out
    for item in params:
        resolved = _deref(item, root)
        key = _param_key(resolved)
        if key is not None:
            out[key] = resolved
    return out


def _expand(node: object, root: object | None, stack: tuple[str, ...] = ()) -> object:
    """Inline local component refs and drop text-only keys (cycle-safe).

    PoC-only helper: it materialises every path through mutual ``$ref``s, which
    is exponential on densely cross-linked schema graphs (fine for this spike's
    fixtures; unsuitable for large production specs). #738 must not reuse this
    approach — compare both sides together and remember visited pairs instead.
    """
    if isinstance(node, list):
        return [_expand(item, root, stack) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str) and ref not in stack:
        target = _resolve_local_component_ref(node, root)
        if target is not node:
            return _expand({**target, **_siblings(node)}, root, (*stack, ref))
    out: dict[str, object] = {}
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            # Property names are data: keep one called "title" or "description".
            out[key] = {
                name: _expand(child, root, stack) for name, child in value.items()
            }
        elif key not in _TEXT_ONLY_KEYS and not str(key).startswith("x-"):
            out[key] = _expand(value, root, stack)
    return out


def _ref_with_siblings_id(node: dict) -> str:
    """Stable identity for a ``$ref`` node including OpenAPI 3.1 siblings."""
    ref = node.get("$ref")
    return _canonical({"$ref": ref, **_siblings(node)})


def _residual_projection(node: object) -> object:
    """Project one tree to residual fields only (for per-doc digest / drift)."""
    if isinstance(node, list):
        if _is_param_list(node):
            return [
                _residual_projection(item)
                for item in sorted(
                    (i for i in node if _param_key(i) is not None or "$ref" in i),
                    key=lambda i: _param_key(i) or ("", str(i.get("$ref", ""))),
                )
            ]
        return [_residual_projection(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, object] = {}
    for key, value in node.items():
        if key in _TEXT_ONLY_KEYS or (isinstance(key, str) and key.startswith("x-")):
            continue
        if key in _MAP_CONTAINERS or key in _PATH_OPERATIONS or key == "components":
            if isinstance(value, dict):
                out[key] = {
                    child: _residual_projection(child_val)
                    for child, child_val in sorted(value.items())
                }
            else:
                out[key] = _residual_projection(value)
            continue
        if key == "content":
            out[key] = value
            continue
        if key == "parameters" and _is_param_list(value):
            out[key] = _residual_projection(value)
            continue
        if key in _OASDIFF_CHECKED_KEYS:
            projected = _residual_projection(value)
            if projected not in ({}, []):
                out[key] = projected
            continue
        out[key] = value
    return out


def _shared_opaque_differs(
    baseline: object,
    candidate: object,
    *,
    root_base: object | None = None,
    root_cand: object | None = None,
    as_map: bool = False,
    components_children: bool = False,
    exact_content: bool = False,
    seen_refs: set[tuple[str, str]] | None = None,
) -> bool:
    """True when residual fields differ on elements present in both trees.

    ``as_map``: name-keyed map — only shared keys, additions ignored.
    ``components_children``: every child of ``components`` is also a map.
    ``exact_content``: compare ``content`` exactly (parameters/headers); body
    content stays shared-key.
    Covered leaves that oasdiff reports at that location are ignored; keywords
    measured as silent (``pattern``, ``multipleOf``, …) stay residual.
    """
    if seen_refs is None:
        seen_refs = set()

    if isinstance(baseline, dict) and isinstance(candidate, dict):
        left_ref, right_ref = baseline.get("$ref"), candidate.get("$ref")
        if not as_map and isinstance(left_ref, str) and left_ref == right_ref:
            # Same target (walked under components); siblings can still differ.
            if _canonical(_siblings(baseline)) != _canonical(_siblings(candidate)):
                return True
        elif not as_map and left_ref != right_ref:
            # Only ref→ref pairs identify both sides; inline→ref must always be
            # compared, because each inline copy can differ. Include OpenAPI 3.1
            # sibling keywords in the memo key so a rename that also changes a
            # silent sibling is not skipped after the first use of the pair.
            if isinstance(left_ref, str) and isinstance(right_ref, str):
                pair = (
                    _ref_with_siblings_id(baseline),
                    _ref_with_siblings_id(candidate),
                )
                if pair in seen_refs:
                    return False
                seen_refs.add(pair)
            baseline = _deref(baseline, root_base)
            candidate = _deref(candidate, root_cand)

        if not as_map:
            left_ap = baseline.get("additionalProperties", True)
            right_ap = candidate.get("additionalProperties", True)
            if not (isinstance(left_ap, dict) and isinstance(right_ap, dict)):
                if left_ap != right_ap:
                    return True
            if len(baseline.get("allOf") or []) != len(candidate.get("allOf") or []):
                return True
            if ("items" in baseline) != ("items" in candidate):
                return True

        if as_map:
            for child in set(baseline) & set(candidate):
                left, right = baseline[child], candidate[child]
                child_as_map = (
                    components_children
                    and isinstance(left, dict)
                    and isinstance(right, dict)
                )
                if _shared_opaque_differs(
                    left,
                    right,
                    root_base=root_base,
                    root_cand=root_cand,
                    as_map=child_as_map,
                    exact_content=exact_content,
                    seen_refs=seen_refs,
                ):
                    return True
            return False

        if "components" in baseline and "components" in candidate:
            left_c, right_c = baseline["components"], candidate["components"]
            if isinstance(left_c, dict) and isinstance(right_c, dict):
                if _shared_opaque_differs(
                    left_c,
                    right_c,
                    root_base=root_base,
                    root_cand=root_cand,
                    as_map=True,
                    components_children=True,
                    seen_refs=seen_refs,
                ):
                    return True

        if "content" in baseline and "content" in candidate:
            left_ct, right_ct = baseline["content"], candidate["content"]
            use_exact = (
                exact_content
                or _looks_like_parameter(baseline)
                or _looks_like_parameter(candidate)
            )
            if use_exact:
                if _canonical(_expand(left_ct, root_base)) != _canonical(
                    _expand(right_ct, root_cand)
                ):
                    return True
            elif isinstance(left_ct, dict) and isinstance(right_ct, dict):
                if _shared_opaque_differs(
                    left_ct,
                    right_ct,
                    root_base=root_base,
                    root_cand=root_cand,
                    as_map=True,
                    seen_refs=seen_refs,
                ):
                    return True
            elif _canonical(_expand(left_ct, root_base)) != _canonical(
                _expand(right_ct, root_cand)
            ):
                return True

        for map_key in _MAP_CONTAINERS:
            if map_key == "content":
                continue
            if map_key not in baseline or map_key not in candidate:
                continue
            left_map, right_map = baseline[map_key], candidate[map_key]
            if not isinstance(left_map, dict) or not isinstance(right_map, dict):
                continue
            # Shared response headers: exact compare with refs expanded.
            if map_key == "headers":
                for name in set(left_map) & set(right_map):
                    if _canonical(_expand(left_map[name], root_base)) != _canonical(
                        _expand(right_map[name], root_cand)
                    ):
                        return True
                continue
            if _shared_opaque_differs(
                left_map,
                right_map,
                root_base=root_base,
                root_cand=root_cand,
                as_map=True,
                exact_content=exact_content,
                seen_refs=seen_refs,
            ):
                return True
            if map_key == "responses":
                # Silent when ``default`` or a range such as ``4XX`` is added/removed.
                for code in set(left_map) ^ set(right_map):
                    if code == "default" or str(code).upper().endswith("XX"):
                        return True
                if "default" in left_map and "default" in right_map:
                    if _shared_opaque_differs(
                        left_map["default"],
                        right_map["default"],
                        root_base=root_base,
                        root_cand=root_cand,
                        seen_refs=seen_refs,
                    ):
                        return True

        for op in _PATH_OPERATIONS:
            if op not in baseline or op not in candidate:
                continue
            if _shared_opaque_differs(
                baseline[op],
                candidate[op],
                root_base=root_base,
                root_cand=root_cand,
                seen_refs=seen_refs,
            ):
                return True

        if "parameters" in baseline and "parameters" in candidate:
            left_map = _param_map(baseline["parameters"], root_base)
            right_map = _param_map(candidate["parameters"], root_cand)
            if left_map or right_map:
                for key in set(left_map) & set(right_map):
                    if _nested_limits_differ(
                        _expand(left_map[key].get("schema"), root_base),
                        _expand(right_map[key].get("schema"), root_cand),
                    ):
                        return True
                    if _shared_opaque_differs(
                        left_map[key],
                        right_map[key],
                        root_base=root_base,
                        root_cand=root_cand,
                        exact_content=True,
                        seen_refs=seen_refs,
                    ):
                        return True
            elif _shared_opaque_differs(
                baseline["parameters"],
                candidate["parameters"],
                root_base=root_base,
                root_cand=root_cand,
                seen_refs=seen_refs,
            ):
                return True

        for key in sorted(set(baseline) & set(candidate)):
            if key in _TEXT_ONLY_KEYS or key in _MAP_CONTAINERS or key in _PATH_OPERATIONS:
                continue
            if key in {"parameters", "components", "content", "security"}:
                continue
            if isinstance(key, str) and key.startswith("x-"):
                continue
            if key in _OASDIFF_CHECKED_KEYS:
                left, right = baseline[key], candidate[key]
                if isinstance(left, dict) and isinstance(right, dict):
                    if _shared_opaque_differs(
                        left,
                        right,
                        root_base=root_base,
                        root_cand=root_cand,
                        exact_content=exact_content,
                        seen_refs=seen_refs,
                    ):
                        return True
                elif isinstance(left, list) and isinstance(right, list):
                    for left_item, right_item in _pair_members(left, right):
                        if isinstance(left_item, dict) and isinstance(right_item, dict):
                            if _shared_opaque_differs(
                                left_item,
                                right_item,
                                root_base=root_base,
                                root_cand=root_cand,
                                seen_refs=seen_refs,
                            ):
                                return True
                continue
            if _canonical(_expand(baseline[key], root_base)) != _canonical(
                _expand(candidate[key], root_cand)
            ):
                return True

        for key in set(baseline) | set(candidate):
            if key in _TEXT_ONLY_KEYS or key in _MAP_CONTAINERS or key in _PATH_OPERATIONS:
                continue
            if key in {"parameters", "components", "content", "security"}:
                continue
            if key in _OASDIFF_CHECKED_KEYS:
                continue
            if isinstance(key, str) and key.startswith("x-"):
                continue
            if (key in baseline) != (key in candidate):
                return True
        # schema ↔ content switches only on parameters / headers.
        if exact_content or _looks_like_parameter(baseline) or _looks_like_parameter(
            candidate
        ):
            for key in ("schema", "content"):
                if (key in baseline) != (key in candidate):
                    return True
        return False

    if isinstance(baseline, list) and isinstance(candidate, list):
        if _is_param_list(baseline) or _is_param_list(candidate):
            left_map = _param_map(baseline, root_base)
            right_map = _param_map(candidate, root_cand)
            for key in set(left_map) & set(right_map):
                if _nested_limits_differ(
                    _expand(left_map[key].get("schema"), root_base),
                    _expand(right_map[key].get("schema"), root_cand),
                ):
                    return True
                if _shared_opaque_differs(
                    left_map[key],
                    right_map[key],
                    root_base=root_base,
                    root_cand=root_cand,
                    exact_content=True,
                    seen_refs=seen_refs,
                ):
                    return True
            return False
        for index in range(min(len(baseline), len(candidate))):
            if isinstance(baseline[index], dict) and isinstance(candidate[index], dict):
                if _shared_opaque_differs(
                    baseline[index],
                    candidate[index],
                    root_base=root_base,
                    root_cand=root_cand,
                    seen_refs=seen_refs,
                ):
                    return True
        return False

    return False


def opaque_surface_digest(raw: bytes) -> str | None:
    """Digest of one document's residual projection (evidence drift checks)."""
    try:
        doc = load_document(raw)
    except (UnicodeDecodeError, ValueError):
        return None
    return sha256_bytes(_canonical(_residual_projection(doc)).encode("utf-8"))


def opaque_surfaces_differ(baseline_raw: bytes, candidate_raw: bytes) -> bool | None:
    """True when shared-element residual fields differ (oasdiff-blind deltas).

    Only elements present in both documents are compared. Parameters match by
    ``(in, name)`` (resolving local ``#/components/parameters/...`` refs);
    property / path / response keys match by name. Text-only fields and
    oasdiff-covered leaves *at locations where oasdiff reports them* are
    ignored. New endpoints or newly added properties do not create a mismatch.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return None
    return _shared_opaque_differs(
        baseline,
        candidate,
        root_base=baseline,
        root_cand=candidate,
        seen_refs=set(),
    )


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
    opaque_mismatch: bool | None = None,
) -> dict:
    """Map one engine outcome to ADR 0021 evidence fields.

    Inputs are restricted to engine output, run-control state, the
    content-derived precheck code, staged fingerprints, and opaque-surface
    comparison. Gold labels are never consulted.

    Empty ``[]`` with differing fingerprints is ``unknown`` /
    ``unconfirmed_change``. INFO-only (or empty) results still become
    ``unknown`` when shared-element residual fields differ (oasdiff-blind
    deltas such as ``servers``, ``style``/``explode``, ``encoding``,
    ``allowEmptyValue``, OAuth flows, ``links``), because those can ride
    alongside a harmless INFO finding. New endpoints / new properties do
    not trigger the opaque mismatch.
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

    if opaque_mismatch is None:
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
