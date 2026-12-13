"""Per-workspace trusted citation origins from connector config (#697).

Derives ``TrustedOriginSet`` from that workspace's GitHub web host(s), Jira
Cloud/DC site base, and optional public application base. Does not invent a
global host registry. Jira Data Center contributes an ``http`` origin only when
``url_provenance == legacy_http_grandfathered``.
"""

from __future__ import annotations

from collections.abc import Sequence

from application.citations.url_policy import TrustedOrigin, TrustedOriginSet
from composition.citations.url_policy import parse_trusted_origin
from domain.jira.workspace_config import JiraUrlProvenance, WorkspaceJiraConfig


def build_trusted_citation_origins(
    *,
    github_web_bases: Sequence[str] = (),
    jira_site_bases: Sequence[str] = (),
    jira_config: WorkspaceJiraConfig | None = None,
    public_base_url: str | None = None,
) -> TrustedOriginSet:
    """Build workspace-scoped trusted origins for citation URL evaluation.

    Args:
        github_web_bases: Absolute GitHub web origins configured for the
            workspace (e.g. ``https://github.com`` or enterprise host).
        jira_site_bases: Absolute Jira Cloud site URLs already known for the
            workspace (OAuth-connected sites). Separate from DC ``base_url``.
        jira_config: Hub Jira row for the workspace; DC ``base_url`` is included
            under https-only rules unless grandfathered http.
        public_base_url: Optional Kernector public application base when already
            configured (#702 setting is out of scope; include only if present).
    """
    collected: set[TrustedOrigin] = set()
    for raw in github_web_bases:
        origin = parse_trusted_origin(raw)
        if origin is not None:
            collected.add(origin)
    for raw in jira_site_bases:
        origin = parse_trusted_origin(raw)
        if origin is not None and origin.scheme == "https":
            collected.add(origin)
    if jira_config is not None:
        collected.update(_origins_from_jira_config(jira_config))
    if public_base_url is not None and public_base_url.strip():
        origin = parse_trusted_origin(public_base_url.strip())
        if origin is not None:
            collected.add(origin)
    return TrustedOriginSet(origins=frozenset(collected))


def _origins_from_jira_config(config: WorkspaceJiraConfig) -> set[TrustedOrigin]:
    if config.edition != "data_center" or not config.base_url:
        return set()
    provenance: JiraUrlProvenance | None = config.url_provenance
    raw = config.base_url.strip()
    origin = parse_trusted_origin(raw)
    if origin is None:
        return set()
    if origin.scheme == "https":
        return {origin}
    if (
        origin.scheme == "http"
        and provenance == "legacy_http_grandfathered"
    ):
        return {origin}
    return set()
