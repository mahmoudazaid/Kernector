"""Secure relative ``$ref`` bundling for contract documents (#736)."""

from __future__ import annotations

import copy
import posixpath
from typing import Any
from urllib.parse import urlparse

_MAX_REF_DEPTH = 32
_MAX_DISTINCT_FILES = 64
_MAX_DOCUMENT_NESTING = 128
_MAX_EXPANDED_NODES = 1_000_000

_REMOTE_SCHEMES = frozenset(
    {"http", "https", "file", "data", "ftp", "git", "ssh"}
)


class BundleError(Exception):
    """Typed bundling failure with a stable reason token."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def bundle_document(
    document: dict[str, Any],
    referenced: dict[str, bytes],
    *,
    parse_bytes,
) -> dict[str, Any]:
    """Return a deep-copied document with relative file refs inlined.

    Companions (or selected subtrees) that contain internal ``#/`` fragment
    refs are refused (ADR 0021 nested-fragment fail-closed). Remote /
    absolute / escaping refs are refused. Internal ``#…`` refs keep siblings.
    Expanded node count is bounded so relative-ref fan-out and YAML alias
    expansion cannot exhaust CPU/memory.
    """
    companions: dict[str, Any] = {}
    walked = 0
    for path, raw in referenced.items():
        companions[path] = parse_bytes(raw)
        walked += _assert_nesting_limit(
            companions[path], budget=_MAX_EXPANDED_NODES - walked
        )

    expanded_nodes = walked + _assert_nesting_limit(
        document, budget=_MAX_EXPANDED_NODES - walked
    )
    root = copy.deepcopy(document)
    used_files: set[str] = set()

    def resolve(node: Any, base_dir: str, stack: tuple[str, ...], depth: int) -> Any:
        if isinstance(node, list):
            return [resolve(item, base_dir, stack, depth) for item in node]
        if not isinstance(node, dict):
            return node

        # Reference Objects carry a string $ref. A schema property literally
        # named "$ref" (value is a schema object) must recurse like any key.
        ref = node.get("$ref")
        if isinstance(ref, str):
            if ref.startswith("#"):
                # Internal fragment: preserve siblings (OAS 3.1 Reference Object).
                return {
                    key: (
                        value
                        if key == "$ref"
                        else resolve(value, base_dir, stack, depth)
                    )
                    for key, value in node.items()
                }
            if len(node) > 1:
                raise BundleError(
                    "unsupported_ref",
                    "unsupported $ref with sibling properties",
                )
            return _resolve_ref(ref, base_dir, stack, depth)

        return {
            key: resolve(value, base_dir, stack, depth)
            for key, value in node.items()
        }

    def _resolve_ref(
        ref: str, base_dir: str, stack: tuple[str, ...], depth: int
    ) -> Any:
        nonlocal expanded_nodes
        if not isinstance(ref, str) or not ref:
            raise BundleError("invalid_ref", "empty or non-string $ref")
        if ref.startswith("#"):
            return {"$ref": ref}

        if depth >= _MAX_REF_DEPTH:
            raise BundleError("depth_exceeded", "bundle depth exceeded")

        try:
            parsed = urlparse(ref)
        except ValueError as exc:
            raise BundleError(
                "invalid_ref",
                f"malformed $ref: {ref}",
            ) from exc
        if parsed.scheme and parsed.scheme.lower() in _REMOTE_SCHEMES:
            raise BundleError(
                "remote_ref",
                f"remote $ref refused: {ref}",
            )
        if parsed.scheme:
            raise BundleError(
                "remote_ref",
                f"scheme-bearing $ref refused: {ref}",
            )
        if ref.startswith("/") or "\\" in ref or ":" in ref.split("#", 1)[0]:
            raise BundleError(
                "escape_ref",
                f"absolute or escaping $ref refused: {ref}",
            )

        path_part, _, fragment = ref.partition("#")
        joined = posixpath.normpath(
            posixpath.join(base_dir, path_part) if base_dir else path_part
        )
        if joined.startswith("../") or joined == ".." or joined.startswith("/"):
            raise BundleError(
                "escape_ref",
                f"$ref escapes document root: {ref}",
            )
        while joined.startswith("./"):
            joined = joined[2:]

        stack_key = f"{joined}#{fragment}"
        if stack_key in stack:
            raise BundleError("cycle", f"$ref cycle involving {stack_key}")
        if joined not in companions:
            raise BundleError(
                "missing_file",
                f"missing relative $ref target: {joined}",
            )

        used_files.add(joined)
        if len(used_files) > _MAX_DISTINCT_FILES:
            raise BundleError("fanout_exceeded", "bundle file count exceeded")

        companion = companions[joined]
        if not isinstance(companion, dict):
            raise BundleError(
                "invalid_ref",
                f"companion {joined} must be a mapping",
            )

        try:
            selected = _pointer_get(companion, fragment)
        except (KeyError, ValueError) as exc:
            raise BundleError(
                "missing_file",
                f"missing $ref pointer target: {ref}",
            ) from exc

        if _contains_fragment_ref(selected):
            raise BundleError(
                "nested_fragment_ref",
                f"companion {joined} contains nested #/ fragment $ref",
            )

        expanded_nodes += _assert_nesting_limit(
            selected, budget=_MAX_EXPANDED_NODES - expanded_nodes
        )

        companion_dir = posixpath.dirname(joined)
        return resolve(
            copy.deepcopy(selected),
            companion_dir,
            stack + (stack_key,),
            depth + 1,
        )

    return resolve(root, "", (), 0)


def _assert_nesting_limit(node: Any, *, budget: int = _MAX_EXPANDED_NODES) -> int:
    """Enforce nesting depth and expanded-node budget; return node count.

    Walks the structure as a tree (no identity memo), so YAML anchors/aliases
    are charged for each expansion site. ``budget`` is the remaining shared
    allowance across primary + companions + inlines.
    """
    if budget <= 0:
        raise BundleError(
            "size_exceeded",
            "expanded document size exceeded",
        )
    count = 0
    stack: list[tuple[Any, int]] = [(node, 0)]
    while stack:
        current, depth = stack.pop()
        count += 1
        if count > budget:
            raise BundleError(
                "size_exceeded",
                "expanded document size exceeded",
            )
        if depth > _MAX_DOCUMENT_NESTING:
            raise BundleError(
                "depth_exceeded",
                "document nesting depth exceeded",
            )
        if isinstance(current, dict):
            for value in current.values():
                stack.append((value, depth + 1))
        elif isinstance(current, list):
            for item in current:
                stack.append((item, depth + 1))
    return count


def _pointer_get(node: Any, fragment: str) -> Any:
    if not fragment or fragment == "/":
        return node
    current = node
    for token in fragment.lstrip("/").split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif (
            isinstance(current, list)
            and token.isascii()
            and token.isdigit()
            # Bound digit length before int(): CPython rejects >4300-digit
            # strings, and a valid index never needs more digits than len().
            and len(token) <= len(str(len(current)))
            and int(token) < len(current)
        ):
            current = current[int(token)]
        else:
            raise KeyError(fragment)
    return current


def _contains_fragment_ref(node: Any) -> bool:
    if isinstance(node, list):
        return any(_contains_fragment_ref(item) for item in node)
    if not isinstance(node, dict):
        return False
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#"):
        return True
    return any(_contains_fragment_ref(value) for value in node.values())
