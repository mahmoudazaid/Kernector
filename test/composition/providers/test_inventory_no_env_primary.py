"""Covered #464 workflows must not call env-primary model factories directly."""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]

_COVERED = (
    "presentation/http/deps.py",
    "composition/mcp/settings.py",
    "composition/evaluate.py",
    "composition/test_design/facade.py",
    "composition/documents.py",
    "composition/github/sync.py",
    "composition/google_drive/sync.py",
    "composition/jira/cloud.py",
    "composition/jira/data_center.py",
)

_FORBIDDEN = re.compile(r"(?<!_)\bbuild_(?:chat|embedding)_model\(")


def test_covered_workflows_do_not_call_env_primary_factories() -> None:
    offenders: list[str] = []
    for relative in _COVERED:
        source = (_ROOT / relative).read_text(encoding="utf-8")
        for match in _FORBIDDEN.finditer(source):
            offenders.append(f"{relative}: {match.group(0)}")
    assert offenders == []
