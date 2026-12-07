"""#572 seam 3: normal workspace setup copy must not instruct JIRA_DC_* routing."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Regions between these markers are documented headless/upgrade/rollback only.
_BEGIN = "BEGIN_HEADLESS_JIRA_ENV"
_END = "END_HEADLESS_JIRA_ENV"

# Instructions that tell operators to configure process DC env for routing.
_FORBIDDEN = re.compile(
    r"(?i)(?:"
    r"set\s+`?JIRA_DC_(?:TOKEN|BASE_URL)`?"
    r"|setting\s+`?JIRA_DC_(?:TOKEN|BASE_URL)`?"
    r"|`?JIRA_DC_(?:TOKEN|BASE_URL)`?\s*/\s*`?JIRA_DC_(?:TOKEN|BASE_URL)`?\s+remain"
    r"|JIRA_DC_(?:TOKEN|BASE_URL)\s*="
    r")"
)

COPY_SURFACES = (
    ".env.example",
    "presentation/http/errors.py",
    "README.md",
    "docs/jira-data-center-workspace-connection.md",
)


def _normal_setup_slices(text: str) -> list[tuple[int, str]]:
    """Return (1-based line, line text) for regions outside headless markers."""
    lines = text.splitlines()
    in_headless = False
    out: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        if _BEGIN in line:
            in_headless = True
            continue
        if _END in line:
            in_headless = False
            continue
        if not in_headless:
            out.append((idx, line))
    return out


def test_normal_setup_surfaces_do_not_instruct_jira_dc_env_routing() -> None:
    offenders: list[str] = []
    for rel in COPY_SURFACES:
        path = REPO_ROOT / rel
        assert path.is_file(), rel
        for lineno, line in _normal_setup_slices(path.read_text(encoding="utf-8")):
            match = _FORBIDDEN.search(line)
            if match:
                offenders.append(f"{rel}:{lineno}:{match.group(0)}")
    assert offenders == []
