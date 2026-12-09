"""Generic Jira createmeta / editmeta / transition field parsing (#410).

Shared by Xray Server (which keeps its Manual/Cucumber field mapping) and
work-item configuration discovery. Parsing is lenient about unknown shapes but
never invents data: a malformed entry is skipped, not guessed.

* Create metadata (paged ``/issue/createmeta/{project}/issuetypes/{id}``) lists
  field objects carrying ``fieldId``.
* Edit metadata (``/issue/{key}/editmeta``) and transition fields map the field
  id to the field object, which has no ``fieldId``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MetaField:
    """One field as Jira describes it, before any provider-neutral mapping."""

    field_id: str
    name: str
    required: bool = False
    has_default: bool = False
    default_value: object = None
    operations: tuple[str, ...] = ()
    schema_type: str | None = None
    schema_items: str | None = None
    schema_custom: str | None = None
    schema_system: str | None = None
    allowed_raw: tuple[Mapping[str, object], ...] | None = None
    has_search_source: bool = False
    raw: Mapping[str, object] | None = None

    @property
    def is_array(self) -> bool:
        return self.schema_type == "array"

    @property
    def is_custom(self) -> bool:
        return self.schema_custom is not None or self.field_id.startswith("customfield_")

    def can(self, operation: str) -> bool:
        """Whether Jira lists ``operation`` (``set``, ``add``, ...) for this field."""
        return operation in self.operations


def mapping(value: object) -> Mapping[str, object]:
    """``value`` when it is an object, else an empty mapping."""
    return value if isinstance(value, Mapping) else {}


def parse_field(field_id: str, raw: object) -> MetaField:
    """Parse one field object (createmeta entry or editmeta/transition value)."""
    meta = mapping(raw)
    schema = mapping(meta.get("schema"))
    name = meta.get("name")
    operations = meta.get("operations")
    options = meta.get("allowedValues")
    return MetaField(
        field_id=field_id,
        name=name if isinstance(name, str) and name.strip() else field_id,
        required=meta.get("required") is True,
        has_default=meta.get("hasDefaultValue") is True,
        default_value=meta.get("defaultValue"),
        operations=tuple(op for op in operations if isinstance(op, str))
        if isinstance(operations, list)
        else (),
        schema_type=_text(schema.get("type")),
        schema_items=_text(schema.get("items")),
        schema_custom=_text(schema.get("custom")),
        schema_system=_text(schema.get("system")),
        allowed_raw=tuple(o for o in options if isinstance(o, Mapping))
        if isinstance(options, list)
        else None,
        has_search_source=isinstance(meta.get("autoCompleteUrl"), str),
        raw=meta if isinstance(raw, Mapping) else None,
    )


def parse_create_fields(entries: Iterable[Mapping[str, object]]) -> tuple[MetaField, ...]:
    """Fields of a createmeta listing; entries without a string ``fieldId`` are skipped."""
    parsed: list[MetaField] = []
    for entry in entries:
        field_id = entry.get("fieldId")
        if isinstance(field_id, str) and field_id:
            parsed.append(parse_field(field_id, entry))
    return tuple(parsed)


def parse_edit_fields(fields: Mapping[str, object]) -> tuple[MetaField, ...]:
    """Fields of an editmeta / transition ``fields`` object, in payload order."""
    return tuple(parse_field(str(field_id), meta) for field_id, meta in fields.items())


def option_label(option: Mapping[str, object]) -> str | None:
    """Human-readable label of an allowed value, when it has one."""
    for key in ("name", "value", "displayName", "label"):
        label = option.get(key)
        if isinstance(label, str) and label.strip():
            return label
    return None


def option_identity(option: Mapping[str, object]) -> str | None:
    """Stable identity of an allowed value (``id``, then ``key``, then its label)."""
    for key in ("id", "key"):
        value = option.get(key)
        if isinstance(value, str | int) and not isinstance(value, bool) and str(value):
            return str(value)
    return option_label(option)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
