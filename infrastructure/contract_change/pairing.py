"""Pair OpenAPI elements the way the pinned oasdiff engine does.

Path templates ignore parameter names, headers ignore case, and media types
ignore parameters such as ``charset``. Identical media-type keys pair first;
loose identities apply only to leftovers. Duplicate identities on one side
are ambiguous and must fail closed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

_PATH_PARAM = re.compile(r"\{([^}/]+)\}")


class AmbiguousPairing(Exception):
    """Raised when two keys on one side collapse to the same engine identity."""


def path_template_key(path: str) -> str:
    """Return a path identity with parameter names replaced by ``{}``."""
    return _PATH_PARAM.sub("{}", path)


def path_parameter_slots(path: str) -> dict[str, str]:
    """Map each path-parameter name to its position in ``path``."""
    return {name: str(index) for index, name in enumerate(_PATH_PARAM.findall(path))}


def header_key(name: str) -> str:
    """Return a case-insensitive header identity."""
    return name.lower()


def media_type_key(name: str) -> str:
    """Return a media-type identity without parameters."""
    return name.split(";", 1)[0].strip().lower()


def media_type_parameters(name: str) -> str:
    """Return the raw media-type parameter suffix, or empty when absent."""
    parts = name.split(";", 1)
    if len(parts) == 1:
        return ""
    return parts[1].strip().lower()


def parameter_identity(
    location: str,
    name: str,
    *,
    path_slots: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Return the engine identity for one parameter.

    Path parameters pair by template position when ``path_slots`` is given.
    Header parameters ignore case. Other locations keep the exact name.
    """
    if location == "header":
        return (location, header_key(name))
    if location == "path" and path_slots is not None and name in path_slots:
        return (location, path_slots[name])
    return (location, name)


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


def pair_media_type_keys(
    left_keys: Iterable[str],
    right_keys: Iterable[str],
) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Pair content-map keys, matching identical names before loose identities.

    Args:
        left_keys (Iterable[str]): Baseline media types.
        right_keys (Iterable[str]): Candidate media types.

    Returns:
        tuple[list[tuple[str, str]], list[str], list[str]]: Shared pairs,
        baseline-only keys, and candidate-only keys.

    Raises:
        AmbiguousPairing: Leftover keys cannot be paired uniquely.
    """
    left = [str(key) for key in left_keys]
    right = [str(key) for key in right_keys]
    right_set = set(right)
    left_set = set(left)
    shared = [(key, key) for key in left if key in right_set]
    left_left = [key for key in left if key not in right_set]
    right_left = [key for key in right if key not in left_set]
    loose_shared, left_left, right_left = _pair_unique_leftovers(
        left_left, right_left, media_type_key
    )
    shared.extend(loose_shared)
    if len(left_left) == 1 and len(right_left) == 1:
        shared.append((left_left[0], right_left[0]))
        return shared, [], []
    if left_left and right_left:
        raise AmbiguousPairing("media-type leftovers")
    return shared, left_left, right_left


def _pair_unique_leftovers(
    left_keys: list[str],
    right_keys: list[str],
    identity: Callable[[str], str],
) -> tuple[list[tuple[str, str]], list[str], list[str]]:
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
