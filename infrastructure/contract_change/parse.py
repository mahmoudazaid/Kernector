"""Safe JSON/YAML parse helpers for contract documents (#736)."""

from __future__ import annotations

import json
from typing import Any

import yaml


class SpecParseError(Exception):
    """Malformed or unsafe document text."""


class _DuplicateKeySafeLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys and keeps dates as strings."""


def _no_duplicates(loader: yaml.SafeLoader, node: yaml.nodes.MappingNode) -> dict:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=False)
        try:
            if key in mapping:
                raise SpecParseError(f"duplicate mapping key: {key!r}")
        except TypeError as exc:
            raise SpecParseError(
                f"unhashable mapping key: {type(key).__name__}"
            ) from exc
        mapping[key] = loader.construct_object(value_node, deep=False)
    return mapping


_DuplicateKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _no_duplicates,
)

# Keep YAML timestamps as plain strings so OpenAPI `format: date` examples
# survive canonical JSON serialization (ADR 0021 lossless success path).
_DuplicateKeySafeLoader.yaml_implicit_resolvers = {
    key: list(resolvers)
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
for _ch, _resolvers in list(_DuplicateKeySafeLoader.yaml_implicit_resolvers.items()):
    _DuplicateKeySafeLoader.yaml_implicit_resolvers[_ch] = [
        (tag, regexp)
        for tag, regexp in _resolvers
        if tag != "tag:yaml.org,2002:timestamp"
    ]


def decode_utf8(raw: bytes) -> str:
    """Decode document bytes as UTF-8 or raise SpecParseError."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SpecParseError("content is not valid UTF-8") from exc


def parse_document_text(text: str, *, media_hint: str) -> Any:
    """Parse JSON or YAML text with safe loaders; reject unsafe tags."""
    stripped = text.lstrip()
    prefer_json = media_hint == "json" or (
        media_hint == "unknown" and stripped[:1] in "{["
    )
    if prefer_json:
        try:
            return _parse_json(text)
        except SpecParseError:
            if media_hint == "json":
                raise
            return _parse_yaml(text)
    if media_hint == "yaml" or media_hint == "unknown":
        try:
            return _parse_yaml(text)
        except SpecParseError:
            if media_hint == "yaml":
                raise
            return _parse_json(text)
    raise SpecParseError("unable to determine media type")


def _reject_duplicate_keys(pairs: list[tuple[Any, Any]]) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key, value in pairs:
        if key in mapping:
            raise SpecParseError(f"duplicate mapping key: {key!r}")
        mapping[key] = value
    return mapping


def _parse_json(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except SpecParseError:
        raise
    except RecursionError as exc:
        raise SpecParseError("document nesting depth exceeded") from exc
    except json.JSONDecodeError as exc:
        raise SpecParseError(f"malformed JSON: {exc.msg}") from exc
    except ValueError as exc:
        # e.g. integer digit-limit on huge unquoted numbers
        raise SpecParseError(f"malformed JSON: {exc}") from exc


def _parse_yaml(text: str) -> Any:
    try:
        loaded = yaml.load(text, Loader=_DuplicateKeySafeLoader)
    except SpecParseError:
        raise
    except RecursionError as exc:
        raise SpecParseError("document nesting depth exceeded") from exc
    except yaml.YAMLError as exc:
        raise SpecParseError(f"malformed YAML: {exc}") from exc
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        # SafeConstructor raises built-ins for bad !!int/!!float/!!bool/!!timestamp
        raise SpecParseError(f"malformed YAML scalar: {exc}") from exc
    return loaded
