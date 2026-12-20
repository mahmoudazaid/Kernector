"""Pair OpenAPI elements the way the pinned oasdiff engine does.

Path templates ignore parameter names, headers ignore case, and media types
ignore parameters such as ``charset``. Duplicate identities on one side are
ambiguous and must fail closed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

_PATH_PARAM = re.compile(r"\{[^}/]+\}")


class AmbiguousPairing(Exception):
    """Raised when two keys on one side collapse to the same engine identity."""


def path_template_key(path: str) -> str:
    """Return a path identity with parameter names replaced by ``{}``."""
    return _PATH_PARAM.sub("{}", path)


def header_key(name: str) -> str:
    """Return a case-insensitive header identity."""
    return name.lower()


def media_type_key(name: str) -> str:
    """Return a media-type identity without parameters."""
    return name.split(";", 1)[0].strip().lower()


def pair_map_keys(
    left_keys: Iterable[str],
    right_keys: Iterable[str],
    identity: Callable[[str], str],
) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Pair map keys by engine identity.

    Args:
        left_keys (Iterable[str]): Baseline keys.
        right_keys (Iterable[str]): Candidate keys.
        identity (Callable[[str], str]): Engine identity for one key.

    Returns:
        tuple[list[tuple[str, str]], list[str], list[str]]: Shared
        ``(left_key, right_key)`` pairs, keys only on the left, and keys only
        on the right.

    Raises:
        AmbiguousPairing: Two keys on one side share an identity.
    """
    left_index = _index_keys(left_keys, identity)
    right_index = _index_keys(right_keys, identity)
    shared_ids = left_index.keys() & right_index.keys()
    shared = [(left_index[ident], right_index[ident]) for ident in shared_ids]
    removed = [left_index[ident] for ident in left_index.keys() - right_index.keys()]
    added = [right_index[ident] for ident in right_index.keys() - left_index.keys()]
    return shared, removed, added


def _index_keys(
    keys: Iterable[str], identity: Callable[[str], str]
) -> dict[str, str]:
    indexed: dict[str, str] = {}
    for key in keys:
        ident = identity(str(key))
        if ident in indexed:
            raise AmbiguousPairing(ident)
        indexed[ident] = str(key)
    return indexed
