#!/usr/bin/env python3
"""Rebuild #734 Config F competitive & market intelligence artifacts (F1–F13).

Documentation research only — does not invent measured benchmark scores.
Verification date for this pass: 2026-12-15.
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parents[1]
COMP = SPIKE / "competitors"
sys.path.insert(0, str(SPIKE))

from contracts.competitor_matrix import (  # noqa: E402
    COMPETITOR_CAPABILITY_KEYS,
    COMPETITOR_META,
    COMPETITOR_SUBCONFIGS,
    MARKET_REGIONS,
    validate_adoption_matrix,
    validate_customer_matrix,
    validate_feature_matrix,
    validate_market_entry_matrix,
    validate_market_entry_recommendations,
    validate_market_presence_matrix,
    validate_pricing_matrix,
)

VERIFICATION_DATE = "2026-12-15"
PREV_UNKNOWN = {"cells": 158, "total": 230, "pct": 68.7}


def cell(
    status: str,
    source_url: str,
    evidence_description: str,
    *,
    limitations: str = "Documentation review only; no hands-on competitor execution in this pass.",
    evidence_type: str = "documentation",
    publication_date: str | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "status": status,
        "source_url": source_url,
        "product_version_or_verification_date": VERIFICATION_DATE,
        "evidence_description": evidence_description,
        "evidence_type": evidence_type,
        "verification_limitations": limitations,
    }
    if publication_date:
        out["publication_date"] = publication_date
    return out


def unknown(url: str, note: str) -> dict[str, Any]:
    return cell(
        "UNKNOWN",
        url,
        note + " Missing public documentation is not classified as VERIFIED_UNSUPPORTED.",
        limitations="Public documentation silence or insufficient detail; hands-on not performed.",
    )


def stamp_dates(matrix: dict[str, Any]) -> None:
    matrix["verification_date"] = VERIFICATION_DATE
    for entry in matrix["competitors"].values():
        for cap in entry["capabilities"].values():
            cap["product_version_or_verification_date"] = VERIFICATION_DATE


def apply_f1_revalidation(caps: dict[str, Any]) -> None:
    """Revalidate F1 self-hosted and vendor independence with DC connector nuance."""
    teamwork = "https://www.atlassian.com/software/teamwork-graph"
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/migration/rovo-connectors-data-center",
        (
            "Rovo itself runs on Atlassian Cloud. Data Center connectors sync Jira/Confluence "
            "DC content into Cloud Teamwork Graph for Rovo; requires Cloud Standard+ and is "
            "not a fully self-hosted Rovo deployment."
        ),
        limitations=(
            "Docs confirm hybrid Cloud+DC indexing, not on-prem Rovo. Community posts indicate "
            "no DC-native Rovo roadmap; not independently verified with Atlassian sales."
        ),
        publication_date="2025-07-04",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_UNSUPPORTED",
        "https://support.atlassian.com/organization-administration/docs/connect-jira-data-center-to-teamwork-graph/",
        (
            "Product remains Atlassian Cloud-bound: third-party and Data Center connectors "
            "feed Teamwork Graph/Rovo in Cloud and require an active Cloud plan. Connector "
            "breadth does not equal vendor-independent deployment or BYOK model control."
        ),
        limitations=(
            "Verified against official connector docs. Contradictory marketing that implies "
            "'works with DC' without Cloud still depends on Cloud Rovo runtime."
        ),
        publication_date="2025-07-04",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        "https://www.atlassian.com/platform/mcp",
        (
            "Atlassian documents a public Remote MCP Server platform page listing "
            "ChatGPT, Claude, Cursor, and VS Code as clients. External-toolchain "
            "evaluation depends on Atlassian / Jira MCP access."
        ),
        limitations=(
            "Docs-verified MCP availability; hands-on auth/tenant access not completed "
            "in this spike. Rovo Cloud agents remain a separate surface."
        ),
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        (
            "Rovo is included with eligible Atlassian Cloud plans (Standard+ family per "
            "product marketing). Exact seat/SKU pricing varies by Cloud edition; enterprise "
            "contracts are quote-based."
        ),
        limitations="List inclusion verified at marketing level; no customer spend figures.",
    )
    caps["jira_xray_integration"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        (
            "Native Jira / Rovo Cloud platform; Xray is a Marketplace app commonly used "
            "with Jira. First-party Rovo↔Xray impact sync for planning-time change risk "
            "was not verified on official Rovo pages reviewed."
        ),
        limitations=(
            "Xray integration depth UNKNOWN without vendor docs or hands-on; "
            "Jira-native only verified as platform home. Prior planner feature URL 404'd."
        ),
    )
    caps["automatic_requirements_traceability"] = cell(
        "VERIFIED_PARTIAL",
        teamwork,
        (
            "Teamwork Graph documents relationship types across work items, goals, PRs, "
            "and documents that enable connected requirements/work-item navigation for Rovo."
        ),
        limitations=(
            "Graph relationships ≠ dual-reviewed ALM requirements traceability matrices. "
            "Hands-on graph completeness not measured."
        ),
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        teamwork,
        (
            "Teamwork Graph includes IssueAssociatedPR and DevOps connector relationships "
            "linking issues to repositories/PRs across connected code hosts."
        ),
        limitations="Not a precise code-graph dependency analyzer like Sourcegraph/CAST.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        teamwork,
        (
            "Graph connects teams, goals, and delivery artifacts enabling cross-team context "
            "for Rovo answers; producer/consumer API contracts are not the primary model."
        ),
        limitations="Organizational graph ≠ contract-level producer/consumer verification.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        (
            "Rovo connectors index third-party sources into Teamwork Graph for cross-tool "
            "search and chat (docs/marketing claim)."
        ),
        limitations="Connector catalog and freshness SLAs need tenant-specific verification.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_PARTIAL",
        teamwork,
        "PR/issue associations support locating related code changes; not SDK consumer blast-radius analysis.",
        limitations="Code impact depth depends on DevOps connectors and Rovo retrieval quality.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        teamwork,
        "Graph activity relationships carry timestamps; Rovo answers cite connected objects.",
        limitations="Not equivalent to #734 dual-reviewed planning-time evidence packs.",
    )
    caps["byok_and_local_models"] = cell(
        "VERIFIED_PARTIAL",
        "https://support.atlassian.com/organization-administration/docs/atlassian-hosted-llms/",
        (
            "Enterprise customers can request Atlassian-hosted LLMs (data stays in Atlassian "
            "Cloud boundary) and CMK/BYOK encryption for in-scope Rovo data. Customer-supplied "
            "or customer-local LLM model hosting is not documented as supported."
        ),
        limitations=(
            "Encryption BYOK ≠ bring-your-own-model. Atlassian-hosted LLMs still run on "
            "Atlassian-managed multi-region infrastructure."
        ),
        publication_date="2026-01-23",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/trust/ai",
        "Rovo respects product permissions; data residency options documented for in-scope app data.",
        limitations="Hands-on isolation testing not performed in this spike.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        "Included with eligible Cloud plans; connectors and agent setup are additional admin steps.",
        limitations="No measured TTFUR in this spike.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        (
            "Rovo Chat/Search/Agents can answer impact-style questions over Teamwork Graph "
            "during planning. No dedicated Kernector-equivalent planning-time impact protocol "
            "with frozen GT was verified."
        ),
        limitations="Docs/marketing surface only; no hands-on F1 benchmark.",
    )
    caps["proactive_jira_warnings"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.atlassian.com/software/rovo",
        "Jira AI / Rovo surfaces can warn or summarize risk inside Jira workflows.",
        limitations="Not verified as automated planning-time change-impact gates.",
    )
    caps["automated_and_manual_test_impact"] = unknown(
        "https://www.atlassian.com/software/rovo",
        "First-party Rovo test-impact vs Xray Change Evaluator not confirmed on Rovo pages.",
    )
    caps["business_requirement_conflict_detection"] = unknown(
        teamwork,
        "No clear first-party conflict-detection semantics isolated in Teamwork Graph docs.",
    )
    caps["superseded_requirements_detection"] = unknown(
        teamwork,
        "Supersession / compatibility detection not clearly documented as first-party Rovo capability.",
    )
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        "https://www.atlassian.com/software/rovo",
        "OpenAPI field-level breaking-change detection is outside Rovo/Teamwork Graph's documented category.",
        limitations="Category mismatch — use F2/F5/F6 specialists for this dimension.",
    )
    caps["hypothetical_changes_without_two_revisions"] = unknown(
        "https://www.atlassian.com/software/rovo",
        "Hypothetical/what-if planning without two revisions not clearly documented as product capability.",
    )
    caps["database_schema_change_impact"] = unknown(
        teamwork,
        "No affirmative first-party DB-schema impact product claim located for Rovo.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        "https://www.atlassian.com/trust/ai",
        "No PASS/FAIL/UNCERTAIN-style abstention protocol documented for planning impact answers.",
    )


def apply_f8_sealights(caps: dict[str, Any]) -> None:
    """Resolve SeaLights 404 using current Tricentis documentation."""
    sealights_manual = "https://docs.tricentis.com/all/manuals/sealights.htm"
    tosca_overview = (
        "https://docs.tricentis.com/tosca-latest/en-us/content/"
        "sealights_integration/sealights_integration_overview.htm"
    )
    caps["automated_and_manual_test_impact"] = cell(
        "VERIFIED_SUPPORTED",
        tosca_overview,
        (
            "Official Tosca–SeaLights integration docs describe AI-powered quality "
            "intelligence that maps tests to application code and skips tests covering "
            "unchanged code (change-based / test-impact optimization). SeaLights remains "
            "a distinct Tricentis product (SaaS) integrated with Tosca Cloud execution."
        ),
        limitations=(
            "Docs-verified change-based testing. Manual Xray-style ALM test impact not "
            "the primary claim; SaaS-only SeaLights. Prior marketing URL returned 404."
        ),
        publication_date="2025-01-01",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        sealights_manual,
        (
            "SeaLights documentation hub describes blocking untested code changes and "
            "running tests that cover what changed. Focus is quality/test intelligence "
            "around builds rather than Jira planning-time story review."
        ),
        limitations="Not a Jira planning-time requirement conflict tool; build/test oriented.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_UNSUPPORTED",
        tosca_overview,
        (
            "Tosca SeaLights integration overview states SeaLights is a SaaS-only "
            "solution (compatible with Tosca via Cloud-first execution path)."
        ),
        limitations="SaaS claim from Tosca docs; agent components still talk to SeaLights cloud.",
    )
    caps["mcp_and_external_ai_interoperability"] = unknown(
        sealights_manual,
        "No public SeaLights MCP server documentation found in this pass.",
    )
    caps["jira_xray_integration"] = unknown(
        sealights_manual,
        "SeaLights docs emphasize Tosca/CI agents; dedicated Xray native integration "
        "not confirmed from SeaLights manuals reviewed.",
    )
    caps["pricing_and_tco"] = unknown(
        "https://www.tricentis.com/",
        "Public list pricing for Tricentis SeaLights not found; enterprise sales quote expected.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_UNSUPPORTED",
        sealights_manual,
        "SeaLights is a Tricentis-branded SaaS quality intelligence product.",
        limitations="Ownership under Tricentis confirmed via docs.tricentis.com manuals.",
    )
    na = (
        "SeaLights / Tricentis quality intelligence is documented around test-impact and "
        "change-based testing. This ALM/requirements or OpenAPI capability is outside "
        "that category."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "api_field_level_breaking_change_detection",
        "byok_and_local_models",
    ):
        caps[key] = cell(
            "NOT_APPLICABLE",
            sealights_manual,
            na,
            limitations="Category mismatch.",
        )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        tosca_overview,
        "Maps tests to application code across builds; not a general code-search dependency graph.",
        limitations="Quality/test intelligence niche.",
    )
    caps["cross_team_producer_consumer_impact"] = unknown(
        sealights_manual,
        "Producer/consumer API impact not a primary documented SeaLights claim.",
    )
    caps["consumer_code_and_sdk_impact"] = unknown(
        sealights_manual,
        "SDK consumer impact beyond test-to-code mapping not clearly documented.",
    )
    caps["hypothetical_changes_without_two_revisions"] = unknown(
        sealights_manual,
        "What-if without build revisions not clearly documented.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        tosca_overview,
        "Integrates with Tosca/CI agents for test+code evidence; not Jira+requirements packs.",
        limitations="Tricentis ecosystem oriented.",
    )
    caps["database_schema_change_impact"] = unknown(
        sealights_manual,
        "DB-schema impact not clearly isolated as a first-party public claim.",
    )
    caps["proactive_jira_warnings"] = unknown(
        sealights_manual,
        "Proactive Jira warning surfaces not verified as primary product UX.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        sealights_manual,
        "Build/test coverage maps provide provenance of quality evidence; ALM freshness not primary.",
        limitations="Not #734 dual-review packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        sealights_manual,
        "Abstention protocol not documented for planning impact.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        tosca_overview,
        "SaaS tenant isolation expected under Tricentis cloud; detailed claims need security review.",
        limitations="No hands-on verification.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        tosca_overview,
        "Requires agents/CI wiring and Tosca/Cloud execution path; enterprise onboarding.",
        limitations="No measured TTFUR.",
    )


def apply_f4_teamscale(caps: dict[str, Any]) -> None:
    docs = "https://docs.teamscale.com/"
    tracing = "https://docs.teamscale.com/introduction/agile-requirements-tracing/"
    tools = (
        "https://docs.teamscale.com/reference/supported-technologies/"
        "requirements-management-tools/"
    )
    caps["automated_and_manual_test_impact"] = cell(
        "VERIFIED_SUPPORTED",
        "https://teamscale.com/cases/tag/automotive",
        (
            "Teamscale case studies document Test-Gap analysis (untested code areas) "
            "alongside code quality analysis for automotive customers."
        ),
        evidence_type="customer_case_study",
        limitations="Case-study claim; hands-on Test-Gap run not executed in this spike.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://teamscale.com/pricing",
        (
            "Live Teamscale pricing page (verified 2026-12-15): Starter €39 and "
            "Enterprise €115 per contributor per month, billed annually; on-premises "
            "included with Enterprise."
        ),
        limitations=(
            "Published list / marketing bands only; not verified customer invoices. "
            "Re-check live cart before commercial quotes."
        ),
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        "https://teamscale.com/",
        "Teamscale is offered for on-premises / self-hosted enterprise deployments alongside cloud options per product marketing.",
        limitations="Edition matrix details require sales confirmation for air-gapped BYOK.",
    )
    caps["automatic_requirements_traceability"] = cell(
        "VERIFIED_SUPPORTED",
        tracing,
        (
            "Official Teamscale docs describe importing specification items from "
            "requirements tools and linking them to production code and tests via "
            "code references / test annotations, with a Requirements Tracing perspective."
        ),
        limitations="Docs-verified; hands-on Polarion/Jira connector not run in this spike.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        tracing,
        (
            "Agile requirements tracing docs describe merge-request review checklists "
            "listing specification items potentially impacted by code changes. This is "
            "MR/code-change oriented, not a native Jira planning-time multi-source story reviewer."
        ),
        limitations="Different workflow surface than Kernector planning protocol.",
    )
    caps["jira_xray_integration"] = cell(
        "VERIFIED_PARTIAL",
        tools,
        (
            "Supported requirements-management tools list includes Jira (plus Polarion, "
            "Azure DevOps, RTC/Jazz, Codebeamer, GitLab Issues). Xray-native test ALM "
            "depth is not separately documented as a first-party product."
        ),
        limitations="Jira issue import ≠ Xray test-impact AI; Xray specifics UNKNOWN.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_SUPPORTED",
        tracing,
        "Requirements, code, and tests are linked and visualized (verification matrix, widgets).",
        limitations="Connector catalog depth needs hands-on verification.",
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Multi-repo/code-quality analysis is a core Teamscale capability; not a general code-search platform.",
        limitations="Architecture depth differs from CAST Imaging / Sourcegraph.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        tracing,
        "Impacted specification items in MRs support cross-team awareness of requirement/code sync.",
        limitations="Not API contract producer/consumer testing.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        tracing,
        "Spec-item import + code references provide provenance; freshness SLAs not published.",
        limitations="Not #734 dual-review evidence packs.",
    )
    caps["business_requirement_conflict_detection"] = unknown(
        tracing,
        "Impacted-spec checklists documented; explicit conflict-detection semantics not isolated.",
    )
    caps["superseded_requirements_detection"] = unknown(
        tracing,
        "Supersession detection not clearly documented as a distinct product capability.",
    )
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        docs,
        "OpenAPI field-level breaking-change rulesets are outside Teamscale's documented quality/traceability category.",
        limitations="Category mismatch.",
    )
    caps["hypothetical_changes_without_two_revisions"] = unknown(
        docs,
        "What-if without two revisions not clearly documented as a first-party capability.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Code change impact surfaces via analysis/findings; SDK consumer graphs not the primary claim.",
        limitations="Code-quality oriented.",
    )
    caps["database_schema_change_impact"] = unknown(
        docs,
        "DB-schema impact not clearly isolated as a first-party public claim beyond generic analysis.",
    )
    caps["proactive_jira_warnings"] = cell(
        "VERIFIED_PARTIAL",
        tracing,
        "Merge-request annotations for impacted specification items are proactive in code review; not Jira story warnings.",
        limitations="Git host surface, not Jira planning inbox.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        docs,
        "No first-class PASS/FAIL/UNCERTAIN abstention protocol documented for planning impact.",
    )
    caps["mcp_and_external_ai_interoperability"] = unknown(
        docs,
        "No public Teamscale MCP server documentation found in this pass.",
    )
    caps["byok_and_local_models"] = unknown(
        docs,
        "Customer-supplied / local LLM BYOK policy not confirmed in public docs reviewed.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        "https://teamscale.com/",
        "Enterprise on-prem deployments support customer-controlled isolation; detailed claims need deployment review.",
        limitations="No hands-on tenant isolation verification.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        "https://teamscale.com/",
        "Independent CQSE commercial stack; self-hostable; not Atlassian/Tricentis locked.",
        limitations="Still CQSE vendor dependency.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        tracing,
        "Requires connector setup for requirements tools + code hosts; well-documented tutorials.",
        limitations="No measured TTFUR in this spike.",
    )


def apply_f3_itemis(caps: dict[str, Any]) -> None:
    url = "https://www.itemis.com/en/products/itemis-analyze/"
    caps["automatic_requirements_traceability"] = cell(
        "VERIFIED_SUPPORTED",
        url,
        (
            "itemis ANALYZE documents non-invasive end-to-end traceability across "
            "requirements, architecture, code, and tests with impact analysis on requirement change."
        ),
        limitations="Docs + named customer quotes on product page; hands-on not run.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        url,
        (
            "Impact analysis on requirement change is documented (affected components, "
            "tests, safety evidence). Not identical to Kernector Jira-story planning workflow."
        ),
        limitations="Domain is regulated ALM/traceability; Jira-native UX not the primary surface.",
    )
    caps["business_requirement_conflict_detection"] = unknown(
        url,
        "Impact/traceability is documented; explicit conflict-detection semantics not clearly isolated in public copy.",
    )
    caps["pricing_and_tco"] = cell(
        "UNKNOWN",
        url,
        "Public list pricing not published; quote-only enterprise licensing expected.",
        limitations="Do not invent contract values; quote-only.",
    )
    caps["automated_and_manual_test_impact"] = cell(
        "VERIFIED_SUPPORTED",
        url,
        "Product page documents tests in the end-to-end traceability/impact chain with requirements and code.",
        limitations="Docs/marketing; hands-on not run.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_SUPPORTED",
        url,
        "Non-invasive connectors across requirements, architecture, code, and tests are a core claim.",
        limitations="Connector catalog depth needs hands-on verification.",
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Architecture/code linkage supports multi-artifact impact; not a general code-search platform.",
        limitations="Regulated ALM context; multi-repo DevOps breadth unclear from marketing alone.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Traceability across disciplines supports cross-team impact of requirement changes.",
        limitations="Not API contract producer/consumer testing.",
    )
    caps["superseded_requirements_detection"] = unknown(
        url,
        "Impact analysis documented; explicit supersession detection semantics not clearly isolated.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Enterprise ALM tooling historically deployed on-prem for regulated customers; confirm edition matrix with sales.",
        limitations="Deployment options not fully enumerated on public marketing page reviewed.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Independent of Atlassian/Tricentis suites; still itemis commercial stack.",
        limitations="Vendor lock-in to itemis connectors/process.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Non-invasive connectors reduce migration friction vs rip-and-replace ALM; still enterprise onboarding.",
        limitations="No measured TTFUR.",
    )
    caps["authorization_and_data_isolation"] = unknown(
        url,
        "Enterprise isolation claims not detailed enough in public marketing for VERIFIED_* status.",
    )
    caps["jira_xray_integration"] = unknown(
        url,
        "Jira/Xray first-party planning integration not verified from public pages reviewed.",
    )
    caps["mcp_and_external_ai_interoperability"] = unknown(
        url,
        "No public itemis ANALYZE MCP server documentation found in this pass.",
    )
    caps["byok_and_local_models"] = unknown(
        url,
        "BYOK/local LLM policy not confirmed in public documentation reviewed.",
    )
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        url,
        "OpenAPI field-level breaking-change detection is outside itemis ANALYZE's documented ALM/traceability category.",
        limitations="Category mismatch.",
    )
    caps["hypothetical_changes_without_two_revisions"] = unknown(
        url,
        "What-if without two revisions not clearly documented as a distinct product capability.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Code artifacts participate in impact analysis; SDK consumer graphs not the primary claim.",
        limitations="Depth of code analysis depends on connectors.",
    )
    caps["database_schema_change_impact"] = unknown(
        url,
        "DB-schema impact not clearly isolated as a first-party public claim.",
    )
    caps["proactive_jira_warnings"] = unknown(
        url,
        "Proactive Jira warning surfaces not verified as primary product UX.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        url,
        "Traceability links provide provenance across ALM artifacts; freshness SLAs not published.",
        limitations="Not #734 dual-review evidence packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        url,
        "Explicit abstention protocol not documented in public copy reviewed.",
    )


def apply_f5_pactflow(caps: dict[str, Any]) -> None:
    docs = "https://docs.pactflow.io/"
    breaking = (
        "https://support.smartbear.com/swagger/docs/contract-testing/"
        "swagger-contract-testing-university/bi-directional-contract-testing/"
        "workshop/10-breaking-change-detection/"
    )
    onprem = (
        "https://support.smartbear.com/pactflow-on-premises/docs/en/user-guide/"
        "contract-testing/bi-directional-contract-testing/compatibility-checks.html"
    )
    mcp_blog = (
        "https://smartbear.com/blog/practice-what-you-pact-catch-breaking-api-changes-"
        "before-production-in-the-smartbear-mcp/"
    )
    caps["api_field_level_breaking_change_detection"] = cell(
        "VERIFIED_SUPPORTED",
        breaking,
        (
            "Official SmartBear contract-testing docs describe breaking-change detection "
            "via can-i-deploy / compatibility checks (consumer subset of provider contract / OAS)."
        ),
        limitations="API-contract niche; not requirements/Jira planning tool.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_SUPPORTED",
        "https://pactflow.io/",
        "Bi-directional contract testing addresses producer/consumer impact across teams.",
        limitations="Docs review; no hands-on PactFlow org in this pass.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://pactflow.io/pricing/",
        "PactFlow publishes SaaS pricing tiers (published list).",
        limitations="Confirm current SKUs on pricing page; enterprise may differ.",
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "VERIFIED_PARTIAL",
        breaking,
        (
            "can-i-deploy evaluates whether a proposed consumer/provider version is safe "
            "against environment contracts — a deploy-gate what-if, not a free-form story draft."
        ),
        limitations="Requires published contracts/versions; not ALM planning-time evidence packs.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_SUPPORTED",
        docs,
        "Consumer-driven contracts encode consumer expectations; provider changes that break consumers are blocked.",
        limitations="Contract-level, not full SDK AST impact graphs.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        onprem,
        "PactFlow On-Premises documentation exists for self-hosted contract testing deployments.",
        limitations="Feature parity vs SaaS edition must be confirmed per SKU.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_PARTIAL",
        mcp_blog,
        (
            "SmartBear documents an MCP Server that calls PactFlow APIs (network, deploy, "
            "can-i-deploy) and uses Pact consumer tests as a compatibility gate."
        ),
        limitations=(
            "Blog/engineering evidence for SmartBear MCP ↔ PactFlow API; not a general "
            "planning-time impact MCP. Hands-on tenant not run."
        ),
        publication_date="2026-08-11",
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Multi-service contract networks / pacticipant graphs relate services; not general code dependency graphs.",
        limitations="Contract graph ≠ Sourcegraph-style code graph.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Contracts, verification results, and environments form multi-artifact evidence for deploy safety.",
        limitations="Not Jira+Xray+requirements evidence packs.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        breaking,
        "Deploy-gate impact before release is documented; not native Jira planning-time story review.",
        limitations="Different workflow surface than Kernector planning protocol.",
    )
    # Category-mismatch ALM cells
    na = (
        "PactFlow's documented category is API contract testing. This ALM/requirements "
        "capability is outside that category."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "jira_xray_integration",
        "database_schema_change_impact",
        "proactive_jira_warnings",
    ):
        caps[key] = cell("NOT_APPLICABLE", docs, na, limitations="Category mismatch.")
    caps["automated_and_manual_test_impact"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Contract verification results act as deploy gates; not Xray-style ALM test selection.",
        limitations="Contract tests ≠ manual/automated ALM suite impact.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Published contract versions and verification results provide provenance for deploy decisions.",
        limitations="Not #734 dual-review planning evidence packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        docs,
        "can-i-deploy is binary/gated; first-class UNCERTAIN abstention protocol not documented.",
    )
    caps["byok_and_local_models"] = cell(
        "NOT_APPLICABLE",
        docs,
        "BYOK/local LLM hosting is outside PactFlow's documented contract-testing category.",
        limitations="Category mismatch.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        "https://pactflow.io/",
        "SaaS and on-prem deployments support org isolation; detailed tenant claims need edition review.",
        limitations="No hands-on isolation verification.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        "https://pactflow.io/",
        "SmartBear commercial product; on-prem option reduces SaaS lock-in but not vendor lock-in.",
        limitations="SmartBear ownership.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        docs,
        "Requires consumer/provider contract publishing and CI can-i-deploy wiring; well-documented university path.",
        limitations="No measured TTFUR.",
    )


def apply_f2_optic(caps: dict[str, Any]) -> None:
    # useoptic.com is NXDOMAIN; GitHub repo archived 2026-01-12 (Optic Labs → Atlassian).
    optic_wiki = "https://github.com/opticdev/optic/wiki"
    optic_repo = "https://github.com/opticdev/optic"
    for cap in caps.values():
        url = str(cap.get("source_url") or "")
        if "useoptic.com" in url or "optic.dev" in url:
            cap["source_url"] = optic_wiki
            if cap.get("status") in {"VERIFIED_SUPPORTED", "VERIFIED_PARTIAL"}:
                cap["status"] = "UNKNOWN"
                cap["verification_limitations"] = (
                    "Prior claim cited dead useoptic.com host; re-verify against "
                    "archived GitHub wiki only. Do not invent successor products."
                )
                cap.pop("limitations", None)
    caps["api_field_level_breaking_change_detection"] = cell(
        "VERIFIED_PARTIAL",
        optic_wiki,
        (
            "Historical Optic wiki/docs describe OpenAPI diff / prevent-breaking-changes "
            "workflows. The opticdev/optic GitHub repository was archived on 2026-01-12; "
            "www.useoptic.com resolves NXDOMAIN."
        ),
        limitations=(
            "Do not treat as an active independent product. Archive status is a kill "
            "signal for new Optic-only integrations; do not invent successor products."
        ),
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "UNKNOWN",
        optic_repo,
        (
            "Prior VERIFIED_PARTIAL claim relied on dead useoptic.com docs. "
            "Hypothetical-change semantics against archived Optic are unverified."
        ),
        limitations="Re-verify against archived wiki/docs only; do not invent successors.",
    )
    # Category-mismatch cells for an archived OpenAPI-diff CLI/SaaS.
    na_reason = (
        "Optic's documented historical category is OpenAPI/API change detection. "
        "This ALM/requirements/Jira capability is outside that category. Repository "
        "archived 2026-01-12; do not invent successor products."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "automated_and_manual_test_impact",
        "jira_xray_integration",
        "database_schema_change_impact",
        "proactive_jira_warnings",
        "planning_time_change_impact",
    ):
        caps[key] = cell(
            "NOT_APPLICABLE",
            optic_wiki,
            na_reason,
            limitations="Category mismatch + archived product — not VERIFIED_UNSUPPORTED.",
        )
    caps["pricing_and_tco"] = cell(
        "NOT_APPLICABLE",
        optic_repo,
        "Independent Optic commercial SaaS is inactive (repo archived; marketing host NXDOMAIN).",
        limitations="Do not invent successor Atlassian SKU pricing as Optic TCO.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_PARTIAL",
        optic_repo,
        "Historically open-source CLI runnable locally; commercial SaaS is inactive/archived.",
        limitations="Archive status; no supported commercial self-host SKU verified.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        optic_repo,
        "Open-source CLI historically vendor-light; Optic Labs acquisition/archive ends active independence story.",
        limitations="Do not treat archived Optic as a live competitor for new buys.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        optic_wiki,
        "Historical CLI onboarding via wiki; no active commercial onboarding path verified.",
        limitations="Archived product.",
    )
    caps["mcp_and_external_ai_interoperability"] = unknown(
        optic_repo,
        "No public Optic MCP server documentation found; product archived.",
    )
    caps["byok_and_local_models"] = cell(
        "NOT_APPLICABLE",
        optic_repo,
        "BYOK/local LLM hosting is outside Optic's historical OpenAPI-diff category.",
        limitations="Category mismatch.",
    )
    caps["authorization_and_data_isolation"] = unknown(
        optic_repo,
        "SaaS isolation claims cannot be re-verified against live Optic docs (archived).",
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        optic_wiki,
        "Historical Optic workflows compared API specs across services; not a general code dependency graph.",
        limitations="Archived; API-spec oriented only.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        optic_wiki,
        "OpenAPI diff historically helped producer/consumer API coordination.",
        limitations="Archived product; not ALM planning-time impact.",
    )
    caps["consumer_code_and_sdk_impact"] = unknown(
        optic_wiki,
        "SDK/consumer code impact beyond OpenAPI diff not clearly documented in archived wiki reviewed.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "NOT_APPLICABLE",
        optic_wiki,
        "Multi-source Jira/Xray/requirements evidence packs are outside Optic's historical category.",
        limitations="Category mismatch.",
    )
    caps["evidence_provenance_and_freshness"] = unknown(
        optic_wiki,
        "Provenance/freshness protocol for planning evidence not verified in archived docs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        optic_wiki,
        "Abstention protocol not verified in archived Optic documentation.",
    )


def apply_f6_bump(caps: dict[str, Any]) -> None:
    home = "https://bump.sh/"
    caps["api_field_level_breaking_change_detection"] = cell(
        "VERIFIED_SUPPORTED",
        home,
        "Bump.sh documents API changelog and breaking-change detection for OpenAPI/AsyncAPI.",
        limitations="API documentation niche only.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://bump.sh/pricing",
        "Bump.sh publishes subscription pricing (published list).",
        limitations="Confirm current plan limits; not customer spend.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        home,
        (
            "Bump.sh product and pricing pages list MCP servers as a plan feature for "
            "external AI clients."
        ),
        limitations="Docs/marketing claim; hands-on MCP session not run in this spike.",
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Diff/preview of API document changes is a core docs workflow; not ALM story what-if.",
        limitations="Requires API specs; not Jira planning evidence.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Shared API docs/changelogs help producer/consumer coordination across teams.",
        limitations="Documentation surface, not contract can-i-deploy gates.",
    )
    caps["consumer_code_and_sdk_impact"] = unknown(
        home,
        "SDK generation/docs may exist; consumer code impact depth not clearly verified beyond docs niche.",
    )
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Multi-API hubs can document multiple services; not a general code dependency graph.",
        limitations="API-docs niche.",
    )
    caps["self_hosted_deployment"] = unknown(
        home,
        "Self-hosted / air-gapped edition claims not confirmed from public pages reviewed.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "API change previews help before publish; not native Jira planning-time multi-source review.",
        limitations="Different workflow surface.",
    )
    na = (
        "Bump.sh's documented category is API documentation / changelog. This "
        "ALM/requirements capability is outside that category."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "automated_and_manual_test_impact",
        "jira_xray_integration",
        "database_schema_change_impact",
        "proactive_jira_warnings",
        "cross_source_evidence_discovery",
        "byok_and_local_models",
    ):
        caps[key] = cell("NOT_APPLICABLE", home, na, limitations="Category mismatch.")
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Versioned API docs/changelogs provide document provenance; ALM freshness not primary.",
        limitations="Not #734 dual-review evidence packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        home,
        "Abstention protocol not documented for planning impact.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "SaaS org/workspace isolation expected; detailed claims need edition review.",
        limitations="No hands-on verification.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Independent API-docs SaaS; still Bump vendor dependency.",
        limitations="Not Atlassian/Tricentis locked.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Upload/connect OpenAPI specs; lightweight relative to enterprise ALM.",
        limitations="No measured TTFUR.",
    )


def apply_f7_codescene(caps: dict[str, Any]) -> None:
    home = "https://codescene.com/"
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "CodeScene analyzes code health, hotspots, and organizational factors; multi-repo support documented at product level.",
        limitations="Not API contract or Jira requirement impact specialist.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://codescene.com/pricing/",
        (
            "CodeScene publishes plan pricing on its pricing page (EUR bands observed "
            "in this pass, e.g. per active author monthly)."
        ),
        limitations="Enterprise quotes may differ; confirm live SKUs before quoting.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        home,
        (
            "CodeScene home and pricing pages document a CodeHealth MCP Server for "
            "external AI clients."
        ),
        limitations="Docs/marketing claim; hands-on MCP session not run in this spike.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        home,
        "CodeScene documents on-prem / self-hosted enterprise options alongside cloud.",
        limitations="Confirm edition matrix for MCP/AI features.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Code health / hotspot insights can inform change risk; not native Jira multi-source planning review.",
        limitations="Code-health niche.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Organizational / knowledge-loss analytics speak to cross-team ownership risk.",
        limitations="Not API producer/consumer contracts.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Hotspot/coupling analysis can surface high-risk modules; not SDK contract impact.",
        limitations="Code-health oriented.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Requires repository connection and analysis onboarding; documented enterprise path.",
        limitations="No measured TTFUR.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Enterprise self-host supports customer-controlled isolation; SaaS isolation edition-dependent.",
        limitations="No hands-on verification.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Independent commercial stack; self-hostable; not Atlassian/Tricentis locked.",
        limitations="Still CodeScene vendor dependency.",
    )
    na = (
        "CodeScene's documented category is code health / technical debt / organizational "
        "analytics. This ALM/requirements or OpenAPI capability is outside that category."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "api_field_level_breaking_change_detection",
        "jira_xray_integration",
        "database_schema_change_impact",
        "proactive_jira_warnings",
        "byok_and_local_models",
    ):
        caps[key] = cell("NOT_APPLICABLE", home, na, limitations="Category mismatch.")
    caps["automated_and_manual_test_impact"] = unknown(
        home,
        "Test-gap style claims not clearly verified as first-party product positioning in this pass.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Multi-repo code + organizational data; not Jira+Xray+API evidence packs.",
        limitations="Evidence types differ from #734 protocol.",
    )
    caps["hypothetical_changes_without_two_revisions"] = unknown(
        home,
        "What-if without two revisions not clearly documented.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        home,
        "Analysis tied to repository revisions; ALM freshness not primary.",
        limitations="Not #734 dual-review packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        home,
        "Abstention protocol not documented for planning impact.",
    )


def apply_f9_sourcegraph(caps: dict[str, Any]) -> None:
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_SUPPORTED",
        "https://sourcegraph.com/",
        "Sourcegraph code search/navigation across repositories is a core documented capability.",
        limitations="Code intelligence ≠ planning-time business requirement impact.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        "https://sourcegraph.com/docs/cody/clients/mcp",
        (
            "Sourcegraph documents MCP client/server interoperability for Cody and agent "
            "workflows (official docs)."
        ),
        limitations="Docs-verified MCP surface; hands-on tenant access not completed.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        "https://sourcegraph.com/",
        "Sourcegraph offers self-hosted enterprise deployments.",
        limitations="Edition/feature matrix for AI features may require Cloud or license add-ons.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_SUPPORTED",
        "https://sourcegraph.com/docs",
        (
            "Precise code intelligence / find-references and cross-repo navigation support "
            "consumer and call-site impact discovery."
        ),
        limitations="Code-level impact only; not Jira requirement conflict detection.",
    )
    caps["business_requirement_conflict_detection"] = cell(
        "NOT_APPLICABLE",
        "https://sourcegraph.com/",
        (
            "Sourcegraph's documented product category is code search / intelligence / Cody. "
            "Business-requirement conflict detection is outside that category."
        ),
        limitations="Category mismatch — not a verified negative claim.",
    )
    caps["superseded_requirements_detection"] = cell(
        "NOT_APPLICABLE",
        "https://sourcegraph.com/",
        "Requirements supersession is outside Sourcegraph's documented code-intelligence category.",
        limitations="Category mismatch.",
    )
    caps["jira_xray_integration"] = unknown(
        "https://sourcegraph.com/docs",
        "No first-party Jira/Xray planning-time impact integration verified in docs reviewed.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/",
        "Self-hosted or Cloud onboarding with code host connections; well-documented enterprise path.",
        limitations="No measured time-to-first-useful-result in this spike.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/pricing",
        "Sourcegraph publishes Cloud/Enterprise commercial packaging; enterprise often quote-based.",
        limitations="Confirm live SKUs; no verified customer invoices.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/docs",
        "Enterprise auth, permissions, and self-host isolation documented at product level.",
        limitations="Tenant isolation details depend on deployment topology.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/",
        "Self-hostable analysis of customer codebases; commercial Sourcegraph licensing for enterprise AI.",
        limitations="Independence from Atlassian/Tricentis yes; from Sourcegraph vendor no.",
    )
    caps["byok_and_local_models"] = unknown(
        "https://sourcegraph.com/docs",
        "Customer-supplied / local LLM BYOK policy for Cody not confirmed as affirmative docs claim.",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/",
        (
            "Code-level blast-radius and Cody-assisted impact questions are documented. "
            "Not a native Jira planning-time multi-source story reviewer."
        ),
        limitations="Different workflow surface than Kernector planning protocol.",
    )
    caps["automatic_requirements_traceability"] = cell(
        "NOT_APPLICABLE",
        "https://sourcegraph.com/",
        "Requirements ALM traceability is outside Sourcegraph's documented category.",
        limitations="Category mismatch.",
    )
    caps["database_schema_change_impact"] = unknown(
        "https://sourcegraph.com/docs",
        "No clear affirmative DB-schema impact product claim located beyond generic code search.",
    )
    caps["proactive_jira_warnings"] = cell(
        "NOT_APPLICABLE",
        "https://sourcegraph.com/",
        "Proactive Jira warning surfaces are outside Sourcegraph's documented category.",
        limitations="Category mismatch.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/",
        "Multi-repo code hosts and optional docs/context sources; not Jira+Xray+API evidence packs.",
        limitations="Evidence types differ from #734 cross-source protocol.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/",
        "Cross-repo references can surface producer/consumer code relationships across teams.",
        limitations="Ownership/team semantics are inferred from code, not ALM ownership graphs.",
    )
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        "https://sourcegraph.com/",
        "OpenAPI field-level breaking-change rulesets are outside Sourcegraph's documented category.",
        limitations="Category mismatch.",
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/docs",
        "Cody/search can reason about proposed edits; not a formal contract can-i-deploy matrix.",
        limitations="Docs-level capability; not measured against #734 GT.",
    )
    caps["automated_and_manual_test_impact"] = unknown(
        "https://sourcegraph.com/docs",
        "Test discovery via code graph is possible; Xray/manual ALM test-impact product claim not verified.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        "https://sourcegraph.com/docs",
        "Code host revision metadata supports provenance of code evidence; ALM freshness not primary.",
        limitations="Not equivalent to dual-reviewed planning-time evidence packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        "https://sourcegraph.com/docs",
        "No first-class PASS/FAIL/UNCERTAIN abstention protocol documented for planning impact.",
    )


def f11_cast_caps() -> dict[str, Any]:
    base = "https://doc.castsoftware.com/imaging/"
    mcp = "https://doc.castsoftware.com/imaging/mcp-server/imaging/"
    docker = "https://doc.castsoftware.com/imaging/install/global/docker/"
    caps = {k: unknown(base, f"No clear public CAST Imaging claim for {k}.") for k in COMPETITOR_CAPABILITY_KEYS}
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_SUPPORTED",
        base,
        "CAST Imaging documents architectural graphs, inter-application dependencies, and transaction/data-flow exploration.",
        limitations="Requires source analysis onboarding; not Jira planning UI.",
    )
    caps["cross_team_producer_consumer_impact"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "MCP tools for change impact (objects, data graphs, transactions) identify blast radius of code/service/table changes.",
        limitations="Code/architecture impact, not business-requirement conflict detection.",
        publication_date="2026-11-09",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Documented 'check the impact of a change' MCP workflows before changing methods/services/tables.",
        limitations="Assumes analyzed application already in CAST; not native Jira story reviewer.",
    )
    caps["database_schema_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "MCP/docs highlight table/data-graph impact for schema-related objects.",
        limitations="Depends on analysis coverage of DB artifacts; no #734 DB GT scenario shared with F10 Atlas.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        "https://doc.castsoftware.com/imaging/mcp-server/connect/",
        "Official CAST Imaging MCP Server docs for Copilot/Claude/Cursor clients.",
        publication_date="2026-11-09",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        docker,
        "CAST Imaging documents Linux Docker self-hosted installation scenarios (analysis, Viewer, Gatekeeper).",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        "https://doc.castsoftware.com/imaging/install/before-you-start/components/",
        "Imaging-services Auth/SSO (Keycloak) documented for access control.",
        limitations="Full tenant isolation claims need enterprise deployment review.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        base,
        "Self-hosted analysis of customer source; still CAST commercial stack.",
        limitations="Independence from Atlassian/Tricentis yes; from CAST vendor no.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        base,
        "Onboarding requires packaging source, analysis nodes, and result publication — multi-step vs SaaS plug-in.",
        limitations="No measured time-to-first-useful-result in this spike (docs only).",
    )
    caps["pricing_and_tco"] = unknown(
        "https://www.castsoftware.com/",
        "Public list pricing not located; enterprise quote expected.",
    )
    caps["api_field_level_breaking_change_detection"] = unknown(
        base,
        "Architecture impact ≠ OpenAPI field-level breaking-change rulesets.",
    )
    caps["jira_xray_integration"] = unknown(
        base,
        "No verified first-party Jira/Xray planning integration in docs reviewed.",
    )
    caps["byok_and_local_models"] = unknown(
        mcp,
        "MCP connects external AI clients; BYOK/local model policy not confirmed.",
    )
    na = (
        "CAST Imaging's documented category is application architecture / dependency "
        "graphs. This ALM requirements or OpenAPI capability is outside that category."
    )
    for key in (
        "business_requirement_conflict_detection",
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "jira_xray_integration",
        "proactive_jira_warnings",
    ):
        caps[key] = cell("NOT_APPLICABLE", base, na, limitations="Category mismatch.")
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        base,
        "OpenAPI field-level breaking-change rulesets are outside CAST Imaging's documented category.",
        limitations="Category mismatch — architecture impact ≠ OpenAPI rulesets.",
    )
    caps["automated_and_manual_test_impact"] = unknown(
        base,
        "Test selection / ALM test impact not clearly documented as a first-party CAST Imaging claim.",
    )
    caps["consumer_code_and_sdk_impact"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Change-impact MCP tools identify blast radius of code/service objects including consumers in the graph.",
        limitations="Requires analyzed application; not SDK packaging specifically.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        base,
        "Multi-layer architecture artifacts (transactions, data graphs) within analyzed apps; not Jira+Xray packs.",
        limitations="Evidence types differ from #734 protocol.",
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Documented 'check the impact of a change' workflows before modifying methods/services/tables.",
        limitations="Assumes objects already in CAST analysis.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        base,
        "Analysis results tied to published Imaging snapshots; ALM freshness not primary.",
        limitations="Not #734 dual-review packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        mcp,
        "No first-class PASS/FAIL/UNCERTAIN abstention protocol documented for planning impact.",
    )
    return caps


def f12_xray_caps() -> dict[str, Any]:
    ai = "https://www.getxray.app/xrays-ai-capabilities/"
    mcp = "https://docs.getxray.app/space/XRAYCLOUD/1864335368/Xray%20MCP"
    caps = {k: unknown(ai, f"No clear public Xray AI Hub claim for {k}.") for k in COMPETITOR_CAPABILITY_KEYS}
    caps["automated_and_manual_test_impact"] = cell(
        "VERIFIED_SUPPORTED",
        mcp,
        (
            "Xray MCP Change Evaluator skill cross-references code/PR changes against Xray "
            "Tests with PASS/FAIL/UNCERTAIN risk — documented AI test impact. AI Test "
            "Prioritization also documented on AI capabilities page."
        ),
        limitations="MCP is closed beta; behavior may change. Not planning-time requirements conflict.",
        publication_date="2026-10-20",
    )
    caps["jira_xray_integration"] = cell(
        "VERIFIED_SUPPORTED",
        ai,
        "Xray is a native Atlassian Jira testing app; AI Hub features (prioritization, Rovo summarizer, MCP) build on Xray in Jira.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Official Xray MCP server (100+ tools) + agent skills; closed beta access required.",
        limitations="Closed beta — configuration not public; access blocker for hands-on.",
        publication_date="2026-10-20",
    )
    caps["planning_time_change_impact"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Change Evaluator targets code/PR impact on tests; Rovo Test Plan Summarizer aids release risk. Not full multi-source story risk reviewer.",
        limitations="Beta MCP; docs-only in this pass.",
    )
    caps["proactive_jira_warnings"] = cell(
        "VERIFIED_PARTIAL",
        ai,
        "AI prioritization and plan summarization surface risk inside Jira/Xray workflows.",
        limitations="Not equivalent to Kernector provenance/abstention protocol.",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_PARTIAL",
        "https://www.getxray.app/",
        "Xray exists for Jira Cloud and Data Center editions; AI Hub / MCP availability is edition- and beta-dependent.",
        limitations="Confirm which AI features ship on DC vs Cloud before claiming parity.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_UNSUPPORTED",
        ai,
        "Xray AI Hub is tightly coupled to Atlassian Jira / Xray product line.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        "https://marketplace.atlassian.com/apps/1211769/xray-test-management-for-jira",
        (
            "Xray is Paid via Atlassian Marketplace (Standard/Advanced editions; "
            "Enterprise support SKU). getxray.app/pricing returns HTTP 404."
        ),
        limitations="Published Marketplace commercial model; enterprise may negotiate. AI Hub limits are edition-based.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        ai,
        "For existing Xray customers, AI features are in-product; MCP requires beta enrollment.",
        limitations="No measured onboarding time in this spike.",
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "MCP actions run under the connected Xray user permissions.",
        limitations="Beta; enterprise isolation beyond Jira permissions not separately verified.",
    )
    na = (
        "Xray AI Hub's documented category is Jira test management / AI test impact. "
        "This OpenAPI/architecture or requirements-conflict capability is outside that category."
    )
    for key in (
        "api_field_level_breaking_change_detection",
        "database_schema_change_impact",
        "cross_repository_dependency_analysis",
    ):
        caps[key] = cell("NOT_APPLICABLE", ai, na, limitations="Category mismatch.")
    caps["business_requirement_conflict_detection"] = unknown(
        ai,
        "Test risk/prioritization documented; explicit business-requirement conflict detection not isolated.",
    )
    caps["superseded_requirements_detection"] = unknown(
        ai,
        "Supersession detection not clearly documented as a distinct Xray AI capability.",
    )
    caps["automatic_requirements_traceability"] = cell(
        "VERIFIED_PARTIAL",
        ai,
        "Xray links tests to Jira issues/requirements coverage; not full multi-ALM architecture traceability.",
        limitations="Jira/Xray coverage ≠ itemis ANALYZE-style end-to-end ALM.",
    )
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Change Evaluator cross-references code/PR changes with Xray tests; multi-source within Jira+SCM.",
        limitations="Beta MCP; not full Jira+API+requirements packs.",
    )
    caps["cross_team_producer_consumer_impact"] = unknown(
        ai,
        "Producer/consumer API impact not a primary Xray AI claim.",
    )
    caps["hypothetical_changes_without_two_revisions"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Change Evaluator assesses proposed PR/code changes against tests before merge.",
        limitations="Beta; code/PR oriented.",
    )
    caps["consumer_code_and_sdk_impact"] = unknown(
        ai,
        "SDK consumer impact beyond test linkage not clearly documented.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        mcp,
        "Xray executions and linked issues provide test evidence provenance; freshness SLAs not published.",
        limitations="Not #734 dual-review packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = cell(
        "VERIFIED_SUPPORTED",
        mcp,
        (
            "Xray MCP Change Evaluator documents PASS/FAIL/UNCERTAIN risk outcomes — "
            "explicit uncertainty/abstention for test impact."
        ),
        limitations="Beta MCP; scope is test impact, not full planning-time requirements conflict.",
        publication_date="2026-10-20",
    )
    caps["byok_and_local_models"] = unknown(
        ai,
        "Customer-supplied / local LLM BYOK for Xray AI Hub not confirmed in public docs reviewed.",
    )
    return caps


def f13_sonar_caps() -> dict[str, Any]:
    product = "https://www.sonarsource.com/products/sonarqube/"
    pricing = "https://www.sonarsource.com/plans-and-pricing/sonarqube/"
    editions = "https://docs.sonarsource.com/sonarqube-server/discovering/sonarqube-server-editions"
    caps = {k: unknown(product, f"No clear public SonarQube claim for {k}.") for k in COMPETITOR_CAPABILITY_KEYS}
    caps["cross_repository_dependency_analysis"] = cell(
        "VERIFIED_PARTIAL",
        editions,
        "SonarQube analyzes projects/branches across DevOps platforms; monorepo/multi-instance features vary by Server edition.",
        limitations="Static analysis / quality — not API contract or requirements conflict tool.",
    )
    caps["jira_xray_integration"] = cell(
        "VERIFIED_PARTIAL",
        "https://docs.sonarsource.com/sonarqube-server/2025.6/server-update-and-maintenance/release-notes",
        "SonarQube Server 2025.6 introduced Jira Cloud integration (app-based). Not Xray test-impact analysis.",
        publication_date="2026-01-21",
    )
    caps["self_hosted_deployment"] = cell(
        "VERIFIED_SUPPORTED",
        pricing,
        "SonarQube Community Build and Server editions are self-hosted; Cloud is separate SaaS offering.",
    )
    caps["pricing_and_tco"] = cell(
        "VERIFIED_PARTIAL",
        pricing,
        (
            "Community Build free; Server editions priced per instance per year by LOC capacity. "
            "Developer marketed from low thousands USD annually in third-party comparisons; "
            "Enterprise/Data Center are contact-sales. Separate published_list vs quote tiers."
        ),
        limitations=(
            "Use official plans page as source of truth. Blog 'starts at $720' is secondary; "
            "confirm live Developer trial pricing. No verified customer invoices."
        ),
    )
    caps["authorization_and_data_isolation"] = cell(
        "VERIFIED_PARTIAL",
        editions,
        "Enterprise/Data Center add governance, IdP integrations, and HA options.",
        limitations="Detailed isolation model depends on deployment.",
    )
    caps["vendor_independence"] = cell(
        "VERIFIED_PARTIAL",
        product,
        "Self-hosted analysis of customer code; commercial SonarSource licensing for Server editions.",
    )
    caps["onboarding_effort"] = cell(
        "VERIFIED_PARTIAL",
        product,
        "Requires scanner setup in CI and quality-gate configuration; well-documented community path.",
        limitations="No measured setup time in this spike.",
    )
    caps["mcp_and_external_ai_interoperability"] = cell(
        "VERIFIED_SUPPORTED",
        "https://docs.sonarsource.com/sonarqube-mcp-server",
        (
            "SonarSource documents a SonarQube MCP Server; the SonarQube product page "
            "lists MCP among integrations."
        ),
        limitations="Docs-verified; hands-on MCP session not run in this spike.",
    )
    caps["automated_and_manual_test_impact"] = unknown(
        product,
        "SonarQube focuses on code quality/security, not Xray-style test selection.",
    )
    # Missing docs ≠ VERIFIED_UNSUPPORTED (PROTOCOL §3.0). Align with F7 NOT_APPLICABLE.
    caps["api_field_level_breaking_change_detection"] = cell(
        "NOT_APPLICABLE",
        product,
        (
            "SonarQube product pages describe code quality/SAST/SCA. OpenAPI field-level "
            "breaking-change detection is outside that documented product category; "
            "docs do not assert absence as a tested negative."
        ),
        limitations="Category mismatch — do not score as measured unsupported.",
    )
    caps["planning_time_change_impact"] = cell(
        "UNKNOWN",
        product,
        (
            "No affirmative SonarQube documentation for Jira planning-time multi-source "
            "change impact was located. PR decoration alone is insufficient evidence."
        ),
        limitations="Do not auto-convert missing docs to VERIFIED_UNSUPPORTED.",
    )
    caps["business_requirement_conflict_detection"] = cell(
        "NOT_APPLICABLE",
        product,
        (
            "Requirements conflict detection is outside SonarQube's documented code-quality "
            "category (same treatment as CodeScene F7 for this capability)."
        ),
        limitations="Category mismatch — not a verified negative claim.",
    )
    na = (
        "SonarQube's documented category is code quality / SAST / SCA. This "
        "ALM/requirements or OpenAPI capability is outside that category."
    )
    for key in (
        "superseded_requirements_detection",
        "automatic_requirements_traceability",
        "cross_team_producer_consumer_impact",
        "hypothetical_changes_without_two_revisions",
        "consumer_code_and_sdk_impact",
        "database_schema_change_impact",
        "proactive_jira_warnings",
        "byok_and_local_models",
    ):
        caps[key] = cell("NOT_APPLICABLE", product, na, limitations="Category mismatch.")
    caps["cross_source_evidence_discovery"] = cell(
        "VERIFIED_PARTIAL",
        product,
        "Issues/findings across projects and DevOps platforms; not Jira+Xray+API evidence packs.",
        limitations="Quality findings ≠ planning evidence protocol.",
    )
    caps["evidence_provenance_and_freshness"] = cell(
        "VERIFIED_PARTIAL",
        editions,
        "Analysis tied to scan revisions / branches; ALM freshness not primary.",
        limitations="Not #734 dual-review packs.",
    )
    caps["explicit_uncertainty_and_abstention"] = unknown(
        product,
        "Quality gates are pass/fail; planning-time UNCERTAIN abstention not documented.",
    )
    caps["automated_and_manual_test_impact"] = cell(
        "NOT_APPLICABLE",
        product,
        "Xray-style ALM test selection is outside SonarQube's documented code-quality category.",
        limitations="Category mismatch.",
    )
    return caps


def count_unknown(matrix: dict[str, Any], configs: tuple[str, ...] | None = None) -> tuple[int, int]:
    unk = total = 0
    for cid, entry in matrix["competitors"].items():
        if configs and cid not in configs:
            continue
        for cell_v in entry["capabilities"].values():
            total += 1
            if cell_v["status"] == "UNKNOWN":
                unk += 1
    return unk, total


def build_feature_matrix() -> dict[str, Any]:
    raw = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    stamp_dates(raw)

    appliers = {
        "F1": apply_f1_revalidation,
        "F2": apply_f2_optic,
        "F3": apply_f3_itemis,
        "F4": apply_f4_teamscale,
        "F5": apply_f5_pactflow,
        "F6": apply_f6_bump,
        "F7": apply_f7_codescene,
        "F8": apply_f8_sealights,
        "F9": apply_f9_sourcegraph,
    }
    for cid, fn in appliers.items():
        fn(raw["competitors"][cid]["capabilities"])
        raw["competitors"][cid]["official_url"] = COMPETITOR_META[cid]["official_url"]
        raw["competitors"][cid]["name"] = COMPETITOR_META[cid]["name"]
        raw["competitors"][cid]["priority"] = COMPETITOR_META[cid]["priority"]

    # F10 Atlas — keep future scope
    raw["competitors"]["F10"]["official_url"] = COMPETITOR_META["F10"]["official_url"]
    for k, c in raw["competitors"]["F10"]["capabilities"].items():
        c["product_version_or_verification_date"] = VERIFICATION_DATE

    raw["competitors"]["F11"] = {
        **{k: COMPETITOR_META["F11"][k] for k in ("name", "priority", "official_url")},
        "capabilities": f11_cast_caps(),
    }
    raw["competitors"]["F12"] = {
        **{k: COMPETITOR_META["F12"][k] for k in ("name", "priority", "official_url")},
        "capabilities": f12_xray_caps(),
    }
    raw["competitors"]["F13"] = {
        **{k: COMPETITOR_META["F13"][k] for k in ("name", "priority", "official_url")},
        "capabilities": f13_sonar_caps(),
    }

    raw["execution_status"] = {
        "F1": "blocked_no_access",
        "F2": "documentation_only",
        "F3": "blocked_no_access",
        "F4": "blocked_no_access",
        "F5": "blocked_no_access",
        "F6": "documentation_only",
        "F7": "documentation_only",
        "F8": "documentation_only",
        "F9": "documentation_only",
        "F10": "not_applicable_future",
        "F11": "blocked_no_access",
        "F12": "blocked_no_access",
        "F13": "documentation_only",
    }
    raw["measured_benchmark_results"] = "not_executed"
    raw["notes"] = (
        "Competitive & market intelligence pass 2026-12-15. Documentation research "
        "separated from hands-on. F11–F13 added. SeaLights evidence updated to "
        "docs.tricentis.com. Hands-on F1/F3/F4/F5/F11/F12 blocked pending access. "
        "Atlas F10 remains future until DB GT approved. WTP deferred to #725/#343."
    )
    # Keep Kernector baseline notes free of removed Config G references.
    kernector = raw.get("kernector_status")
    if isinstance(kernector, dict):
        onboarding = kernector.get("onboarding_effort")
        if isinstance(onboarding, dict):
            onboarding["notes"] = (
                "Not measured as TTFUR benchmark yet; commercial onboarding "
                "metrics deferred to #725/#343."
            )

    unk_all, tot_all = count_unknown(raw)
    unk_f110, tot_f110 = count_unknown(raw, tuple(f"F{i}" for i in range(1, 11)))
    raw["unknown_coverage"] = {
        "previous_f1_f10": PREV_UNKNOWN,
        "updated_f1_f10": {
            "cells": unk_f110,
            "total": tot_f110,
            "pct": round(100.0 * unk_f110 / tot_f110, 1),
        },
        "updated_f1_f13": {
            "cells": unk_all,
            "total": tot_all,
            "pct": round(100.0 * unk_all / tot_all, 1),
        },
    }
    return validate_feature_matrix(raw)


def presence_cell(status: str, url: str, notes: str) -> dict[str, Any]:
    return {"status": status, "source_url": url, "notes": notes}


def build_market_presence() -> dict[str, Any]:
    def regions_unknown(url: str) -> dict[str, Any]:
        return {
            r: presence_cell(
                "UNKNOWN",
                url,
                "No reliable named-customer or office evidence located for this region in this pass. "
                "Do not infer share from logos/jobs/partners alone.",
            )
            for r in MARKET_REGIONS
        }

    competitors: dict[str, Any] = {}
    for cid in COMPETITOR_SUBCONFIGS:
        meta = COMPETITOR_META[cid]
        competitors[cid] = {
            "name": meta["name"],
            "regions": regions_unknown(meta["official_url"]),
        }

    # F1 Atlassian — global SaaS; EU/DE commercial presence well known via Atlassian, but
    # named DE customers for Rovo specifically remain UNKNOWN unless sourced.
    f1 = competitors["F1"]["regions"]
    f1["eu"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        "https://www.atlassian.com/",
        "Atlassian has established EU commercial presence (offices/partners). "
        "Named Germany Rovo-specific customers not verified in this pass → not VERIFIED_CUSTOMERS.",
    )
    f1["germany"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        "https://www.atlassian.com/",
        "Atlassian marketplace/partner ecosystem active in Germany; named Rovo customers not verified here.",
    )
    for r in ("egypt", "saudi_arabia", "uae", "other_gcc", "other_mena"):
        f1[r] = presence_cell(
            "UNKNOWN",
            "https://www.atlassian.com/",
            "Regional Atlassian availability likely via Cloud; local named customers/partners not verified.",
        )

    # F3 itemis — German vendor + named customers
    f3u = "https://www.itemis.com/en/products/itemis-analyze/"
    f3 = competitors["F3"]["regions"]
    f3["germany"] = presence_cell(
        "VERIFIED_CUSTOMERS",
        f3u,
        "Named German/EU automotive customers quoted on product page (Knorr-Bremse, KOSTAL, I.G. Bauerhin, DENSO). "
        "Paid usage confirmed as customers of the product; invoice amounts unknown.",
    )
    f3["eu"] = presence_cell(
        "VERIFIED_CUSTOMERS",
        f3u,
        "Same named customers; itemis AG is EU/Germany-based vendor.",
    )

    # F4 Teamscale — German vendor + BMW/MAN case studies
    f4 = competitors["F4"]["regions"]
    f4["germany"] = presence_cell(
        "VERIFIED_CUSTOMERS",
        "https://teamscale.com/cases/bmw-group",
        "Official case studies: BMW Group quality control; MAN Truck & Bus quality analysis. "
        "German vendor CQSE/Teamscale. Do not extrapolate market share.",
    )
    f4["eu"] = presence_cell(
        "VERIFIED_CUSTOMERS",
        "https://teamscale.com/cases",
        "German automotive cases imply EU commercial adoption; additional EU logos not over-interpreted.",
    )

    # F8 Tricentis — global
    f8 = competitors["F8"]["regions"]
    f8["eu"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        "https://www.tricentis.com/",
        "Tricentis is a global vendor with EU presence; SeaLights-specific named regional customers not verified.",
    )
    f8["germany"] = presence_cell(
        "UNKNOWN",
        "https://docs.tricentis.com/all/manuals/sealights.htm",
        "Tricentis present in DE market generally; SeaLights-named DE customers not verified.",
    )

    # F11 CAST
    f11 = competitors["F11"]["regions"]
    f11["eu"] = presence_cell(
        "VERIFIED_CUSTOMERS",
        "https://learn.castsoftware.com/case-studies/persistent-slashes-time-in-building-modernization-plan-for-leading-energy-providers-key-application",
        "Case studies reference European energy provider, European public transport SI engagement, "
        "Atos European application service centers, Accenture European FS client — customers often anonymized.",
    )
    f11["germany"] = presence_cell(
        "UNKNOWN",
        "https://www.castsoftware.com/",
        "EU cases exist; Germany-specific named customers not isolated in sources reviewed.",
    )
    for r in ("egypt", "saudi_arabia", "uae", "other_gcc", "other_mena"):
        f11[r] = presence_cell(
            "UNKNOWN",
            "https://www.castsoftware.com/",
            "No reliable MENA named-customer evidence located this pass.",
        )

    # F12 Xray — Marketplace global; regional customers UNKNOWN
    f12 = competitors["F12"]["regions"]
    f12["eu"] = presence_cell(
        "VERIFIED_MARKETPLACE_ONLY",
        "https://www.getxray.app/",
        "Xray available on Atlassian Marketplace EU-wide; named regional customers not verified.",
    )
    f12["germany"] = presence_cell(
        "VERIFIED_MARKETPLACE_ONLY",
        "https://www.getxray.app/",
        "Marketplace availability ≠ verified German customer adoption list.",
    )

    # F13 SonarQube — dual HQ (Austin TX + Geneva CH); offices in Bochum DE and UAE.
    contact = "https://www.sonarsource.com/company/contact/"
    f13 = competitors["F13"]["regions"]
    f13["eu"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        contact,
        "SonarSource lists dual headquarters (Austin, Texas and Geneva, Switzerland) and "
        "European offices including Bochum and Barcelona. Geneva is Switzerland (not EU); "
        "EU presence is via offices/partners, not an 'EU HQ' claim. Named MENA customers "
        "not enumerated here.",
    )
    f13["germany"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        contact,
        "Official contact page lists a Bochum, Germany office.",
    )
    f13["uae"] = presence_cell(
        "VERIFIED_OFFICE_OR_PARTNER",
        contact,
        "Official contact page lists a United Arab Emirates office.",
    )

    # F2/F5/F6/F7/F9 — global SaaS; named regional customers not verified
    for cid in ("F2", "F5", "F6", "F7", "F9"):
        competitors[cid]["regions"]["eu"] = presence_cell(
            "UNKNOWN",
            COMPETITOR_META[cid]["official_url"],
            "Global SaaS/product availability does not prove named EU customer adoption without case studies.",
        )

    return validate_market_presence_matrix(
        {
            "verification_date": VERIFICATION_DATE,
            "disclaimer": (
                "Presence cells distinguish named customers, offices/partners, and marketplace-only. "
                "Do not infer market share. MENA often UNKNOWN."
            ),
            "competitors": competitors,
        }
    )


def build_customers() -> dict[str, Any]:
    customers = [
        {
            "company": "BMW Group",
            "country": "Germany",
            "industry": "Automotive and Industrial Software",
            "competitor": "F4",
            "use_case": "Quality control and static analysis for safety-critical automotive software",
            "business_outcome": "Established Quality Control process with Teamscale (qualitative case study; no numeric KPI published on page reviewed)",
            "paid_usage": "confirmed",
            "source_url": "https://teamscale.com/cases/bmw-group",
            "kernector_opportunity": (
                "Complementary: planning-time Jira/story change risk beside Teamscale code quality — "
                "hypothesis only; not a replacement claim. WTP → #725/#343."
            ),
        },
        {
            "company": "MAN Truck & Bus",
            "country": "Germany",
            "industry": "Automotive and Industrial Software",
            "competitor": "F4",
            "use_case": "Automated monitoring of quality criteria for TargetLink models",
            "business_outcome": "Custom quality model automation (case study qualitative)",
            "paid_usage": "confirmed",
            "source_url": "https://teamscale.com/cases",
            "kernector_opportunity": "Complementary change-intelligence for cross-team API/story impact; hypothesis.",
        },
        {
            "company": "Knorr-Bremse",
            "country": "Germany",
            "industry": "Automotive and Industrial Software",
            "competitor": "F3",
            "use_case": "Toolchain-wide traceability analysis and visualization",
            "business_outcome": "Named testimonial on itemis ANALYZE product page (qualitative)",
            "paid_usage": "confirmed",
            "source_url": "https://www.itemis.com/en/products/itemis-analyze/",
            "kernector_opportunity": (
                "Unlikely replacement in ASPICE/safety toolchain; possible complementary "
                "software-delivery pack outside regulated ALM — hypothesis."
            ),
        },
        {
            "company": "KOSTAL",
            "country": "Germany",
            "industry": "Automotive and Industrial Software",
            "competitor": "F3",
            "use_case": "Automotive SPICE traceability requirements",
            "business_outcome": "Supports ASPICE-relevant traceability (testimonial)",
            "paid_usage": "confirmed",
            "source_url": "https://www.itemis.com/en/products/itemis-analyze/",
            "kernector_opportunity": "Complementary only outside core compliance toolchain; hypothesis.",
        },
        {
            "company": "I.G. Bauerhin GmbH",
            "country": "Germany",
            "industry": "Automotive and Industrial Software",
            "competitor": "F3",
            "use_case": "Traceability process efficiency / ASPICE conformity",
            "business_outcome": "Published 70% efficiency increase for traceability processes (vendor page)",
            "paid_usage": "confirmed",
            "source_url": "https://www.itemis.com/en/products/itemis-analyze/",
            "kernector_opportunity": "Outcome is traceability efficiency — crowded vs itemis; REASSESS for Kernector.",
        },
        {
            "company": "DENSO",
            "country": "Japan",
            "industry": "Automotive and Industrial Software",
            "competitor": "F3",
            "use_case": "End-to-end traceability for safety-critical systems",
            "business_outcome": "Integrated toolchain testimonial (qualitative)",
            "paid_usage": "confirmed",
            "source_url": "https://www.itemis.com/en/products/itemis-analyze/",
            "kernector_opportunity": "Outside primary DE/MENA focus; note global automotive pattern.",
        },
        {
            "company": "Atos (European application service centers)",
            "country": "France",
            "industry": "Enterprise Software",
            "competitor": "F11",
            "use_case": "Industrialize ADM with always-on application structure maps",
            "business_outcome": "10–17% ADM efficiency savings; 33% knowledge transfer gain (CAST case PDF)",
            "paid_usage": "confirmed",
            "source_url": "https://www.castsoftware.com/hubfs/pdf-files/stories/Customer-Story_Atos.pdf",
            "kernector_opportunity": (
                "Complementary: CAST owns deep static architecture; Kernector could target "
                "planning-time Jira/Xray impact — hypothesis, not displacement."
            ),
        },
        {
            "company": "Accenture client — European Financial Services (anonymized)",
            "country": "EU (unspecified)",
            "industry": "Fintech",
            "competitor": "F11",
            "use_case": "Modernization discovery for large VB/.NET/SQL applications",
            "business_outcome": "Up to 30% effort reduction in documentation/understanding (Accenture quote)",
            "paid_usage": "confirmed",
            "source_url": "https://www.castsoftware.com/hubfs/Download_CS_Accenture-with-CAST-Imaging/Accenture-boosts-application-discovery-with-CAST-Imaging.pdf",
            "kernector_opportunity": "End customer anonymized; SI motion suggests partner-led distribution hypothesis.",
        },
        {
            "company": "European energy provider (anonymized via Persistent)",
            "country": "EU (unspecified)",
            "industry": "Enterprise Software",
            "competitor": "F11",
            "use_case": "Modernization plan for 7MLOC multi-language monolith",
            "business_outcome": "30% time saved understanding application; plan in six weeks",
            "paid_usage": "confirmed",
            "source_url": "https://learn.castsoftware.com/case-studies/persistent-slashes-time-in-building-modernization-plan-for-leading-energy-providers-key-application",
            "kernector_opportunity": "Architecture modernization ≠ planning-time story risk; complementary hypothesis.",
        },
    ]
    return validate_customer_matrix(
        {
            "verification_date": VERIFICATION_DATE,
            "notes": (
                "Only customers with official case study or on-page testimonial. "
                "Paid usage=confirmed means vendor presents them as customers; invoice amounts unknown. "
                "Willingness to buy Kernector is NOT inferred."
            ),
            "customers": customers,
        }
    )


def build_pricing() -> dict[str, Any]:
    competitors: dict[str, Any] = {}

    def row(
        tier: str,
        url: str,
        notes: str,
        **extra: Any,
    ) -> dict[str, Any]:
        out = {
            "pricing_evidence_tier": tier,
            "source_url": url,
            "notes": notes,
            "currency": extra.get("currency"),
            "billing_period": extra.get("billing_period"),
            "pricing_unit": extra.get("pricing_unit"),
            "free_or_community": extra.get("free_or_community"),
            "self_hosted_licensing": extra.get("self_hosted_licensing"),
            "byok_availability": extra.get("byok_availability", "unknown"),
            "trial_availability": extra.get("trial_availability", "unknown"),
            "verification_date": VERIFICATION_DATE,
        }
        return out

    competitors["F1"] = row(
        "published_list",
        "https://www.atlassian.com/software/rovo",
        "Rovo included with eligible Cloud plans; enterprise quote for large orgs. Not BYOK self-hosted Rovo.",
        currency="USD",
        billing_period="monthly_or_annual",
        pricing_unit="cloud_plan_seats",
        free_or_community="Rovo not on free Cloud in marketing reviewed",
        self_hosted_licensing="Rovo Cloud runtime; DC connectors need Cloud plan",
        trial_availability="via Cloud trial / edition",
        byok_availability="unsupported_for_rovo_runtime",
    )
    competitors["F2"] = row(
        "unknown",
        "https://github.com/opticdev/optic/wiki",
        (
            "Optic public site NXDOMAIN; GitHub repo archived 2026-01-12 under Atlassian. "
            "No live public pricing page confirmed this pass; do not invent."
        ),
    )
    competitors["F3"] = row(
        "quote_only",
        "https://www.itemis.com/en/products/itemis-analyze/",
        "No public list price; enterprise quote-only.",
        currency=None,
        pricing_unit="enterprise_contract",
        free_or_community="none_found",
        self_hosted_licensing="typical for ALM tools; confirm with sales",
        trial_availability="unknown",
    )
    competitors["F4"] = row(
        "published_list",
        "https://teamscale.com/pricing",
        (
            "Live pricing page (2026-12-15): Starter €39 / Enterprise €115 per contributor "
            "per month, billed annually; on-premises with Enterprise."
        ),
        currency="EUR",
        billing_period="monthly_or_annual",
        pricing_unit="per_contributor",
        free_or_community="trial/community claims check live site",
        self_hosted_licensing="available",
        trial_availability="yes_per_marketing",
    )
    competitors["F5"] = row(
        "published_list",
        "https://pactflow.io/pricing/",
        "Published SaaS tiers on PactFlow pricing page.",
        currency="USD",
        billing_period="monthly_or_annual",
        pricing_unit="saas_tier",
        free_or_community="check current free tier",
        self_hosted_licensing="SmartBear enterprise options may exist — confirm",
        trial_availability="yes_typical_saas",
    )
    competitors["F6"] = row(
        "published_list",
        "https://bump.sh/pricing",
        "Published subscription pricing.",
        currency="USD",
        billing_period="monthly_or_annual",
        pricing_unit="saas_tier",
        free_or_community="check current free tier",
        trial_availability="yes_typical_saas",
    )
    competitors["F7"] = row(
        "published_list",
        "https://codescene.com/pricing/",
        "Published plan pricing in EUR (e.g. per active author monthly bands on pricing page).",
        currency="EUR",
        pricing_unit="per_active_author",
        trial_availability="yes_typical",
    )
    competitors["F8"] = row(
        "quote_only",
        "https://docs.tricentis.com/all/manuals/sealights.htm",
        "No public SeaLights list price found; Tricentis enterprise quote. SaaS-only per Tosca docs.",
        pricing_unit="enterprise_contract",
        free_or_community="none_found",
        self_hosted_licensing="saas_only",
        byok_availability="unknown",
        trial_availability="unknown",
    )
    competitors["F9"] = row(
        "quote_only",
        "https://sourcegraph.com/",
        "Enterprise self-hosted/Cloud pricing typically quote-based; public SKUs vary.",
        self_hosted_licensing="available",
        trial_availability="yes_enterprise_trial_common",
    )
    competitors["F10"] = row(
        "not_applicable",
        "https://atlasgo.io/",
        "Open-source schema migration tool; commercial Atlas Cloud may exist separately — future DB scope.",
        free_or_community="open_source_core",
    )
    competitors["F11"] = row(
        "quote_only",
        "https://www.castsoftware.com/",
        "CAST Imaging enterprise licensing; no reliable public list price in this pass. Case studies show SI paid usage without disclosing fees.",
        pricing_unit="enterprise_contract",
        self_hosted_licensing="docker_self_hosted_documented",
        trial_availability="sales_led",
    )
    competitors["F12"] = row(
        "published_list",
        "https://marketplace.atlassian.com/apps/1211769/xray-test-management-for-jira",
        (
            "Atlassian Marketplace listing (Paid via Atlassian; Standard/Advanced editions). "
            "getxray.app/pricing returns HTTP 404."
        ),
        currency="USD",
        billing_period="monthly_or_annual",
        pricing_unit="jira_users_or_edition",
        free_or_community="limited_trial_common_on_marketplace",
        self_hosted_licensing="xray_dc_edition_exists",
        trial_availability="marketplace_trial",
    )
    competitors["F13"] = row(
        "published_list",
        "https://www.sonarsource.com/plans-and-pricing/sonarqube/",
        "Community Build free; Server editions per instance/year by LOC; Enterprise contact sales. Secondary blog cites Developer from ~$720/yr — treat as unconfirmed_third_party_estimate if used.",
        currency="USD",
        billing_period="annual",
        pricing_unit="instance_loc_capacity",
        free_or_community="SonarQube Community Build",
        self_hosted_licensing="yes",
        trial_availability="Developer start free trial on pricing page",
        byok_availability="n/a_for_analysis_engine",
    )

    return validate_pricing_matrix(
        {
            "verification_date": VERIFICATION_DATE,
            "disclaimer": (
                "Separate published_list, quote_only, unconfirmed estimates, and verified spend. "
                "No invented contract values. No verified invoice amounts in this pass."
            ),
            "competitors": competitors,
        }
    )


def adopt_cell(
    status: str,
    url: str,
    notes: str,
    *,
    measured: bool = False,
) -> dict[str, Any]:
    return {
        "status": status,
        "source_url": url,
        "notes": notes,
        "measured": measured,
    }


def build_adoption() -> dict[str, Any]:
    dims_default = (
        "onboarding",
        "integration_effort",
        "manual_traceability",
        "deployment",
        "workflow_integration",
        "switching_costs",
        "marketplace",
        "sales_model",
        "regional_distribution",
        "maintenance",
        "security",
    )
    competitors: dict[str, Any] = {}
    for cid in COMPETITOR_SUBCONFIGS:
        url = COMPETITOR_META[cid]["official_url"]
        competitors[cid] = {
            d: adopt_cell(
                "UNKNOWN",
                url,
                "Insufficient documentation for a verified classification this pass.",
                measured=False,
            )
            for d in dims_default
        }

    # F1
    u = COMPETITOR_META["F1"]["official_url"]
    competitors["F1"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Included in Cloud for eligible plans — low friction if already on Atlassian Cloud. Not measured.",
            ),
            "deployment": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://www.atlassian.com/migration/rovo-connectors-data-center",
                "Cloud SaaS Rovo; DC content via connectors into Cloud. Not fully self-hosted.",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "Native Jira/Confluence/Rovo surface.",
            ),
            "marketplace": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://www.atlassian.com/",
                "Atlassian product/marketplace ecosystem.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Self-serve Cloud + enterprise sales.",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High if displacing Atlassian suite; low as add-on inside suite.",
            ),
            "security": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Cloud permissions/Teamwork Graph respect access; org admin controls.",
            ),
        }
    )

    # F3
    u = COMPETITOR_META["F3"]["official_url"]
    competitors["F3"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Connectors across engineering tools; non-invasive layer — setup non-trivial. Not measured.",
            ),
            "manual_traceability": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Reduces manual matrices but link maintenance still part of process.",
            ),
            "deployment": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Enterprise ALM-style deployment; confirm SaaS vs self-host with vendor.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "Enterprise / partner-led (quote).",
            ),
            "regional_distribution": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "German vendor with DE automotive customers.",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High in regulated ASPICE toolchains once embedded.",
            ),
        }
    )

    # F4
    u = COMPETITOR_META["F4"]["official_url"]
    competitors["F4"].update(
        {
            "deployment": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "Self-hosted and cloud options per marketing.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Self-serve tiers + enterprise.",
            ),
            "regional_distribution": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://teamscale.com/cases/bmw-group",
                "Strong Germany automotive footprint (case studies).",
            ),
            "integration_effort": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Requires analysis pipeline / VCS integration.",
            ),
        }
    )

    # F5
    u = COMPETITOR_META["F5"]["official_url"]
    competitors["F5"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://docs.pactflow.io/",
                "Requires contract tests and CI wiring. Not measured.",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "CI/CD and broker workflows; GitHub etc. common.",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High once contract suites exist; complementary to Kernector more than replace.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://pactflow.io/pricing/",
                "Self-serve SaaS + enterprise (SmartBear).",
            ),
        }
    )

    # F8
    u = "https://docs.tricentis.com/tosca-latest/en-us/content/sealights_integration/sealights_integration_overview.htm"
    competitors["F8"].update(
        {
            "deployment": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "SeaLights SaaS-only per Tosca docs.",
            ),
            "integration_effort": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Agents, build session IDs, Tosca Cloud execution path.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://www.tricentis.com/",
                "Enterprise sales (Tricentis).",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Tosca/CI oriented; not native Jira planning.",
            ),
        }
    )

    # F11
    u = "https://doc.castsoftware.com/imaging/"
    competitors["F11"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Source packaging + analysis nodes; multi-step. Case studies report weeks for deep understanding — not our measurement.",
            ),
            "deployment": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://doc.castsoftware.com/imaging/install/global/docker/",
                "Self-hosted Docker scenarios documented.",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://doc.castsoftware.com/imaging/mcp-server/connect/",
                "MCP for AI clients; IDE/Jira native planning not primary.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://www.castsoftware.com/",
                "Enterprise + SI partner motion (Persistent, Accenture, Atos cases).",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High once analysis corpus established; complementary positioning for Kernector.",
            ),
            "security": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://doc.castsoftware.com/imaging/install/before-you-start/components/",
                "Auth/SSO components documented.",
            ),
            "marketplace": adopt_cell(
                "UNKNOWN",
                "https://www.castsoftware.com/",
                "Atlassian Marketplace presence not verified for Imaging core.",
            ),
        }
    )

    # F12
    u = "https://www.getxray.app/xrays-ai-capabilities/"
    competitors["F12"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "Low if Xray already installed; MCP closed-beta is an access blocker.",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_SUPPORTED",
                u,
                "Native Jira + Xray; Rovo summarizer; MCP agents.",
            ),
            "marketplace": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://www.getxray.app/",
                "Atlassian Marketplace distribution.",
            ),
            "deployment": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://www.getxray.app/",
                "Cloud and DC Xray; AI/MCP edition-dependent.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://marketplace.atlassian.com/apps/1211769/xray-test-management-for-jira",
                "Marketplace self-serve + enterprise editions (getxray.app/pricing is 404).",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High for test management replacement; Kernector complementary for planning-time impact.",
            ),
            "security": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://docs.getxray.app/space/XRAYCLOUD/1864335368/Xray%20MCP",
                "MCP uses Xray user permissions.",
            ),
        }
    )

    # F13
    u = "https://www.sonarsource.com/products/sonarqube/"
    competitors["F13"].update(
        {
            "onboarding": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "CI scanner setup well documented; Community path. Not measured here.",
            ),
            "deployment": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://www.sonarsource.com/plans-and-pricing/sonarqube/",
                "Self-hosted Community/Server; Cloud separate.",
            ),
            "workflow_integration": adopt_cell(
                "VERIFIED_SUPPORTED",
                "https://docs.sonarsource.com/sonarqube-server/discovering/sonarqube-server-editions",
                "GitHub/GitLab/Azure DevOps/Bitbucket; Jira Cloud on Server editions.",
            ),
            "marketplace": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "IDE plugins and marketplace extensions common; not Atlassian-app primary.",
            ),
            "sales_model": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://www.sonarsource.com/plans-and-pricing/sonarqube/",
                "Self-serve Developer trial + enterprise sales.",
            ),
            "switching_costs": adopt_cell(
                "VERIFIED_PARTIAL",
                u,
                "High once quality gates entrenched; different problem space than Kernector planning impact.",
            ),
            "security": adopt_cell(
                "VERIFIED_PARTIAL",
                "https://docs.sonarsource.com/sonarqube-server/discovering/sonarqube-server-editions",
                "IdP/governance features on Enterprise+.",
            ),
        }
    )

    # F10 future
    competitors["F10"]["onboarding"] = adopt_cell(
        "NOT_APPLICABLE",
        "https://atlasgo.io/",
        "Future DB-impact scope until GT approved.",
    )

    return validate_adoption_matrix(
        {
            "verification_date": VERIFICATION_DATE,
            "disclaimer": (
                "measured=false for all cells — no timed onboarding experiments executed. "
                "Documented capabilities only."
            ),
            "competitors": competitors,
        }
    )


def build_market_entry_matrix() -> dict[str, Any]:
    disclaimer = (
        "Market-entry classifications for #734 competitive intelligence only. "
        "Do not claim commercial superiority. Customer willingness to pay remains "
        "with #725 and #343. UNKNOWN competitor capabilities are never treated as "
        "verified Kernector advantages."
    )
    opportunities = [
        {
            "id": "jira_story_change_risk_reviewer",
            "title": "Jira Story Change Risk Reviewer",
            "existing_competitors": ["F1", "F3", "F4", "F12"],
            "verified_competitor_coverage": (
                "F1 owns Jira/Rovo surface (PARTIAL planning impact). F12 strengthens "
                "in-Jira test impact (beta MCP). F3/F4 cover RE/quality niches."
            ),
            "verified_differentiation": (
                "Hypothesized multi-source provenance + abstention before coding — "
                "not hands-on verified vs F1/F12."
            ),
            "target_customer_segment": "Software delivery teams on Jira (fintech, SaaS, telecom)",
            "evidence_of_customer_spending": (
                "Atlassian Cloud + Xray Marketplace pricing show spend on adjacent problems; "
                "not Kernector WTP."
            ),
            "adoption_friction": "Must integrate beside Rovo/Xray, not replace Jira",
            "switching_costs": "Low as add-on; high as suite replacement",
            "distribution_channels": ["Atlassian Marketplace hypothesis", "direct enterprise"],
            "implementation_readiness": "EXPERIMENTAL — Config A harness",
            "required_product_improvements": [
                "Hands-on F1/F12 benchmarks",
                "Connector trust + freshness",
            ],
            "remaining_validation": ["#725/#343", "access for F1/F12"],
            "opportunity_class": "PROMISING_HYPOTHESIS",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "planning_time_business_requirement_conflict",
            "title": "Planning-time Business Requirement Conflict Detection",
            "existing_competitors": ["F3", "F1"],
            "verified_competitor_coverage": "F3 verified for traceability/impact; conflict semantics often UNKNOWN.",
            "verified_differentiation": "Insufficient hands-on proof vs itemis",
            "target_customer_segment": "Regulated automotive vs software-delivery packs (segment carefully)",
            "evidence_of_customer_spending": "itemis customers paying for traceability (DE automotive)",
            "adoption_friction": "ASPICE buyers locked into specialized ALM",
            "switching_costs": "High in regulated toolchains",
            "distribution_channels": ["direct", "system integrators"],
            "implementation_readiness": "PLANNED",
            "required_product_improvements": ["F3 hands-on", "segment strategy"],
            "remaining_validation": ["Do not sell as itemis replacement without evidence"],
            "opportunity_class": "CROWDED_MARKET",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "superseded_requirements_obsolete_functionality",
            "title": "Superseded Requirements and Obsolete Functionality Detection",
            "existing_competitors": ["F3", "F1", "F9"],
            "verified_competitor_coverage": "Mostly UNKNOWN/PARTIAL across matrix",
            "verified_differentiation": "Not verified",
            "target_customer_segment": "Multi-team product orgs with long-lived backlogs",
            "evidence_of_customer_spending": "INSUFFICIENT for this specific problem",
            "adoption_friction": "Needs trusted historical evidence",
            "switching_costs": "Unknown",
            "distribution_channels": ["direct"],
            "implementation_readiness": "PLANNED",
            "required_product_improvements": ["Scenario scoring", "competitor hands-on"],
            "remaining_validation": ["More evidence"],
            "opportunity_class": "INSUFFICIENT_EVIDENCE",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "cross_team_api_change_impact",
            "title": "Cross-team API Change Impact",
            "existing_competitors": ["F2", "F5", "F6"],
            "verified_competitor_coverage": (
                "PactFlow/Bump VERIFIED for contract niches. Optic GitHub archived "
                "2026-01-12; do not treat as an active independent channel."
            ),
            "verified_differentiation": "Only if joined with Jira/Xray/code — unproven",
            "target_customer_segment": "API-producing platform teams",
            "evidence_of_customer_spending": "Published SaaS pricing for PactFlow/Bump",
            "adoption_friction": "Entrenched contract-testing workflows",
            "switching_costs": "High for Pact replacement; lower as complement",
            "distribution_channels": [
                "complement PactFlow/Bump",
                "GitHub",
            ],
            "implementation_readiness": "PLANNED via #735 / oasdiff",
            "required_product_improvements": ["Provider-agnostic contract-change"],
            "remaining_validation": ["Hands-on F5/F6; ignore archived Optic as primary path"],
            "opportunity_class": "CROWDED_MARKET",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "xray_manual_automated_test_impact",
            "title": "Xray Manual and Automated Test Impact",
            "existing_competitors": ["F12", "F8", "F4"],
            "verified_competitor_coverage": (
                "F12 VERIFIED_SUPPORTED for AI test impact (MCP beta). "
                "F8 VERIFIED_SUPPORTED change-based testing via SeaLights docs. "
                "F4 Test-Gap case studies."
            ),
            "verified_differentiation": "Pre-implementation multi-source impact still unproven vs F12/F8",
            "target_customer_segment": "Jira+Xray QA orgs",
            "evidence_of_customer_spending": "Xray Marketplace pricing; Tricentis enterprise",
            "adoption_friction": "MCP beta access; Tricentis stack lock-in",
            "switching_costs": "High vs Xray/SeaLights replacement",
            "distribution_channels": ["Atlassian Marketplace", "complement Xray"],
            "implementation_readiness": "PLANNED",
            "required_product_improvements": ["Xray connector depth", "F12 hands-on"],
            "remaining_validation": ["Beta access", "#725/#343"],
            "opportunity_class": "PROMISING_HYPOTHESIS",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "automatic_cross_source_traceability",
            "title": "Automatic Cross-source Traceability",
            "existing_competitors": ["F3", "F1", "F11", "F9"],
            "verified_competitor_coverage": "F3 strong; F1 Teamwork Graph; F11 architecture graphs",
            "verified_differentiation": "Freshness/provenance hypothesis only",
            "target_customer_segment": "Multi-tool software delivery (non-ASPICE) teams",
            "evidence_of_customer_spending": "itemis/CAST case studies show spend on related problems",
            "adoption_friction": "Connector trust",
            "switching_costs": "Medium",
            "distribution_channels": ["direct", "SI partners"],
            "implementation_readiness": "PLANNED/EXPERIMENTAL",
            "required_product_improvements": ["Evidence protocol completeness"],
            "remaining_validation": ["Hands-on"],
            "opportunity_class": "CROWDED_MARKET",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "vendor_independent_change_intelligence",
            "title": "Vendor-independent Change Intelligence",
            "existing_competitors": [
                "F1",
                "F2",
                "F3",
                "F4",
                "F5",
                "F8",
                "F9",
                "F10",
                "F11",
                "F12",
                "F13",
            ],
            "verified_competitor_coverage": (
                "F1/F12 VERIFIED_UNSUPPORTED for vendor independence. Multiple others are "
                "VERIFIED_PARTIAL (F2–F5, F9–F11, F13) or SaaS-locked (F8). Do not treat "
                "suite lock-in alone as a verified Kernector advantage."
            ),
            "verified_differentiation": (
                "Hypothesis: multi-source planning-time impact without Atlassian/Tricentis "
                "lock-in. Platform self-host exists; commercial demand and superiority vs "
                "PARTIAL competitors unvalidated."
            ),
            "target_customer_segment": "Regulated / data-residency sensitive DE/EU buyers",
            "evidence_of_customer_spending": "Indirect (self-host Sonar/CAST buyers)",
            "adoption_friction": "Prefer suite convenience vs independence",
            "switching_costs": "Depends on suite depth",
            "distribution_channels": ["direct self-host", "partners"],
            "implementation_readiness": "Platform ready; product EXPERIMENTAL",
            "required_product_improvements": ["Productize planning impact on self-host"],
            "remaining_validation": [
                "#725/#343 WTP for independence",
                "Hands-on vs F4/F9/F11/F13",
            ],
            "opportunity_class": "PROMISING_HYPOTHESIS",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
        {
            "id": "self_hosted_byok_change_intelligence",
            "title": "Self-hosted and BYOK Change Intelligence",
            "existing_competitors": ["F1", "F4", "F8", "F9", "F11", "F13"],
            "verified_competitor_coverage": (
                "F1 Rovo not self-hosted; F8 SaaS-only. F4/F9/F11/F13 VERIFIED_SUPPORTED "
                "(or equivalent) for self-hosting, some with VERIFIED_PARTIAL planning-time "
                "impact. byok_and_local_models remains UNKNOWN for all F1–F13 — BYOK gaps "
                "are not established advantages."
            ),
            "verified_differentiation": (
                "Hypothesis only: intersection of self-host + BYOK + planning-time "
                "multi-source impact. Cannot claim sparse coverage while BYOK is UNKNOWN "
                "and F4/F9/F11 already self-host."
            ),
            "target_customer_segment": "Germany/EU enterprises with self-host mandates",
            "evidence_of_customer_spending": "Self-host Sonar/CAST/Teamscale spend exists for adjacent needs",
            "adoption_friction": "Ops burden",
            "switching_costs": "Medium",
            "distribution_channels": ["direct", "regional partners DE/EU"],
            "implementation_readiness": "Platform IMPLEMENTED; CI product EXPERIMENTAL",
            "required_product_improvements": ["Hardening", "partner playbooks"],
            "remaining_validation": [
                "Customer interviews #725/#343",
                "Verify competitor BYOK (currently UNKNOWN)",
            ],
            "opportunity_class": "PROMISING_HYPOTHESIS",
            "customer_willingness_to_pay": "deferred_to_725_343",
        },
    ]
    return validate_market_entry_matrix(
        {
            "verification_date": VERIFICATION_DATE,
            "disclaimer": disclaimer,
            "opportunities": opportunities,
        }
    )


def build_market_entry_recommendations(entry_matrix: dict[str, Any]) -> dict[str, Any]:
    """Keep legacy recommendations file in sync with opportunity classes."""
    action_map = {
        "EVIDENCE_BACKED_OPPORTUNITY": "IMPROVE",
        "PROMISING_HYPOTHESIS": "IMPROVE",
        "CROWDED_MARKET": "INTEGRATE",
        "INSUFFICIENT_EVIDENCE": "REASSESS",
        "REASSESS": "REASSESS",
    }
    candidates = []
    for opp in entry_matrix["opportunities"]:
        candidates.append(
            {
                "id": opp["id"],
                "title": opp["title"],
                "existing_competitors": opp["existing_competitors"],
                "verified_differentiation": opp["verified_differentiation"],
                "evidence_strength": "documentation_only",
                "customer_problem_addressed": opp["title"],
                "implementation_readiness": opp["implementation_readiness"],
                "adoption_friction": opp["adoption_friction"],
                "remaining_validation_requirements": opp["remaining_validation"],
                "recommended_action": action_map[opp["opportunity_class"]],
                "opportunity_class": opp["opportunity_class"],
                "customer_willingness_to_pay": "deferred_to_725_343",
            }
        )
    return validate_market_entry_recommendations(
        {
            "verification_date": VERIFICATION_DATE,
            "disclaimer": entry_matrix["disclaimer"]
            + " Also coordinates with #725 and #343.",
            "candidates": candidates,
        }
    )


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    feature = build_feature_matrix()
    write_json(COMP / "feature_matrix.json", feature)

    presence = build_market_presence()
    write_json(COMP / "market_presence_matrix.json", presence)

    customers = build_customers()
    write_json(COMP / "customer_matrix.json", customers)

    pricing = build_pricing()
    write_json(COMP / "pricing_matrix.json", pricing)

    adoption = build_adoption()
    write_json(COMP / "adoption_matrix.json", adoption)
    # distribution_matrix shares adoption dimensions with regional emphasis
    distribution = deepcopy(adoption)
    distribution["notes"] = (
        "Distribution view of adoption_matrix — same cells; focus regional_distribution "
        "and marketplace/sales_model for channel strategy."
    )
    write_json(COMP / "distribution_matrix.json", distribution)

    entry = build_market_entry_matrix()
    write_json(COMP / "market_entry_matrix.json", entry)
    write_json(COMP / "market_entry_recommendations.json", build_market_entry_recommendations(entry))

    cov = feature["unknown_coverage"]
    print("UNKNOWN F1–F10 before:", PREV_UNKNOWN)
    print("UNKNOWN F1–F10 after:", cov["updated_f1_f10"])
    print("UNKNOWN F1–F13 after:", cov["updated_f1_f13"])
    print("Wrote matrices to", COMP)


if __name__ == "__main__":
    main()
