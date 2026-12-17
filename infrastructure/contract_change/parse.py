"""Safe JSON/YAML parse helpers for contract documents (#736)."""

from __future__ import annotations

import json
from typing import Any

import yaml


class SpecParseError(Exception):
    """Malformed or unsafe document text."""


class _DuplicateKeySafeLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _no_duplicates(loader: yaml.SafeLoader, node: yaml.nodes.MappingNode) -> dict:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=False)
        if key in mapping:
            raise SpecParseError(f"duplicate mapping key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=False)
    return mapping


_DuplicateKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _no_duplicates,
)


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


def _parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecParseError(f"malformed JSON: {exc.msg}") from exc


def _parse_yaml(text: str) -> Any:
    try:
        loaded = yaml.load(text, Loader=_DuplicateKeySafeLoader)
    except SpecParseError:
        raise
    except yaml.YAMLError as exc:
        raise SpecParseError(f"malformed YAML: {exc}") from exc
    return loaded
