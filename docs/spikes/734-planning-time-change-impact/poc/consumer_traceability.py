"""Evaluation-only API consumer traceability.

Searches authorized local source trees for genuine consumer evidence. A
synthetic contract diff is never attached to unrelated tickets. Missing
evidence is recorded as ``NOT_APPLICABLE`` or ``BLOCKED_MISSING_EVIDENCE``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

_HTTP = re.compile(
    r"""(?:requests\.(?:get|post|put|patch|delete)|httpx\.|urlopen\(|fetch\(|axios\.)""",
    re.IGNORECASE,
)
_SKIP_PARTS = {".git", "node_modules", "__pycache__", "graphify-out", "dist"}


def _needle_in_line(line: str, token: str) -> bool:
    """Return whether a consumer needle matches a source line.

    Path-like needles use substring matching. Identifier needles require
    token boundaries so bundled hash fragments are not treated as consumers.

    Args:
        line (str): Source line.
        token (str): Consumer search needle.

    Returns:
        bool: True when the needle is independently present.
    """
    if any(marker in token for marker in ("/", ".", "-")):
        return token.lower() in line.lower()
    return bool(
        re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])",
            line,
        )
    )


def _scan_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def search_consumer_evidence(
    *,
    needles: Iterable[str],
    roots: dict[str, Path],
    max_hits: int = 20,
) -> list[dict[str, Any]]:
    """Find local source hits for consumer needles.

    Args:
        needles (Iterable[str]): Independently chosen consumer strings.
        roots (dict[str, Path]): Repository key to source root.
        max_hits (int): Maximum recorded hits.

    Returns:
        list[dict[str, Any]]: Source hits with line numbers.
    """
    tokens = [item for item in needles if str(item).strip()]
    hits: list[dict[str, Any]] = []
    if not tokens:
        return hits
    for repo, root in roots.items():
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if any(part in _SKIP_PARTS for part in path.parts):
                continue
            if ".bundle." in path.name or path.name.endswith(".map"):
                continue
            if not path.is_file() or path.suffix not in {".py", ".js", ".ts", ".json", ".md"}:
                continue
            text = _scan_text(path)
            if not text:
                continue
            for index, line in enumerate(text.splitlines(), start=1):
                matched = next((token for token in tokens if _needle_in_line(line, token)), None)
                if matched is None:
                    continue
                try:
                    rel = path.relative_to(root).as_posix()
                except ValueError:
                    rel = path.name
                if not rel.startswith(f"{repo}/"):
                    rel = f"{repo}/{rel}"
                hits.append(
                    {
                        "repository": repo,
                        "file": rel,
                        "line": index,
                        "http_client": bool(_HTTP.search(line)),
                        "needle": matched,
                    }
                )
                if len(hits) >= max_hits:
                    return hits
    return hits


def classify_downstream(
    *,
    consumers: list[dict[str, Any]],
    jira_refs: list[str] | None = None,
    tests: list[str] | None = None,
) -> dict[str, Any]:
    """Classify downstream impact from independently found evidence.

    Args:
        consumers (list[dict[str, Any]]): Verified consumer hits.
        jira_refs (list[str] | None): Related Jira identifiers with evidence.
        tests (list[str] | None): Related test artifacts with evidence.

    Returns:
        dict[str, Any]: Downstream status and bound evidence.
    """
    if not consumers:
        return {
            "downstream_impact": "NOT_APPLICABLE",
            "reason": "No genuine consumer, Jira requirement, source-code dependency, or test evidence is bound to this API change.",
            "consumers": [],
            "jira_refs": [],
            "tests": [],
        }
    if not jira_refs and not tests:
        return {
            "downstream_impact": "BLOCKED_MISSING_EVIDENCE",
            "reason": "Consumer code was found, but related Jira requirements and tests are not independently bound.",
            "consumers": consumers,
            "jira_refs": [],
            "tests": [],
        }
    return {
        "downstream_impact": "PROPOSED_PENDING_OWNER_REVIEW",
        "reason": "Consumer evidence exists and remains draft until owner review.",
        "consumers": consumers,
        "jira_refs": list(jira_refs or []),
        "tests": list(tests or []),
    }


def private_api_needles(alias: str) -> list[str]:
    """Return consumer search needles for a private specification alias.

    Args:
        alias (str): ``private_spec_a`` or ``private_spec_b``.

    Returns:
        list[str]: Product identifiers used only as search needles.
    """
    if alias == "private_spec_a":
        return ["ansible-tower", "/api/v2/jobs", "AWX"]
    if alias == "private_spec_b":
        return ["zabbix", "/api_jsonrpc.php"]
    return []
