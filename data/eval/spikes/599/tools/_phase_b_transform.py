#!/usr/bin/env python3
"""Phase B corpus transform for ShopNova spike #599. Run once; not an eval input."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

SPIKE = Path("/Users/oie/development/Kernector/data/eval/spikes/599")
CORPUS_PATH = SPIKE / "corpus.json"
AUDIT_PATH = SPIKE / "reports" / "phase_a_business_domain_audit.json"
OUT_CORPUS = CORPUS_PATH
OUT_GLOSSARY = SPIKE / "domain_glossary.json"
OUT_CHANGELOG = SPIKE / "reports" / "phase_b_semantic_changes.json"
OUT_TRANSFORM = SPIKE / "reports" / "phase_b_corpus_transformation.md"
OUT_VALIDATION = SPIKE / "reports" / "phase_b_corpus_validation.md"
OUT_CLEANUP = SPIKE / "reports" / "phase_b_cleanup_report.md"
OUT_MAPPING = SPIKE / "reports" / "phase_b_erpnext_feature_mapping.md"
OUT_SRE_TRIAL = SPIKE / "reports" / "phase_b_native_stock_reservation_trial.md"
OUT_AUDIT_B = SPIKE / "reports" / "phase_b_business_domain_audit.md"
PREV_SHA = "590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a"

# Native Stock Reservation Entry statuses (installed ERPNext bench)
NATIVE_SRE_STATUSES = [
    "Draft",
    "Partially Reserved",
    "Reserved",
    "Partially Delivered",
    "Partially Used",
    "Delivered",
    "Cancelled",
    "Closed",
]

# Ordered phrase replacements (longer / more specific first)
# Applied to REPLACE tickets; KEEP uses narrower scrub sets.
PHRASE_MAP_REPLACE: list[tuple[str, str]] = [
    ("Transfer Policy Groups", "Stock Transfer Rules"),
    ("Transfer Policy Group", "Stock Transfer Rule"),
    ("transfer policy groups", "stock transfer rules"),
    ("transfer policy group", "stock transfer rule"),
    ("Operational Channels", "Fulfillment Lines"),
    ("operational channels", "fulfillment lines"),
    ("Operational Channel", "Fulfillment Line"),
    ("operational channel", "fulfillment line"),
    ("Equipment Channels Tab", "Order Fulfillment Lines Tab"),
    ("Equipment Channels", "Order Fulfillment Lines"),
    ("equipment channels", "order fulfillment lines"),
    ("Channels tab", "Fulfillment Lines tab"),
    ("Channels Tab", "Fulfillment Lines Tab"),
    ("channels tab", "fulfillment lines tab"),
    ("Channels Summary", "Fulfillment Lines Summary"),
    ("channels summary", "fulfillment lines summary"),
    ("Channel Status", "Line Status"),
    ("channel status", "line status"),
    ("Rated capacity", "Planned quantity"),
    ("rated capacity", "planned quantity"),
    ("Throughput (Live)", "Processing rate (live)"),
    ("Error Rate", "Failure rate"),
    ("error rate", "failure rate"),
    ("Inventory Monitor", "Stock Availability Dashboard"),
    ("inventory monitor", "stock availability dashboard"),
    ("Job Orchestrator", "Background Job Queue"),
    ("job orchestrator", "background job queue"),
    ("Fulfillment Equipment", "Stock Items"),
    ("fulfillment equipment", "stock items"),
    ("Equipment Inventory", "Item Stock Inventory"),
    ("equipment inventory", "item stock inventory"),
    ("Equipment Management", "Item & Stock Lifecycle"),
    ("Configure Equipment", "Configure Stock Transfer"),
    ("configure Equipment", "configure Stock Transfer"),
    ("managed equipment", "stock item"),
    ("Managed Equipment", "Stock Item"),
    ("Equipment details", "Item details"),
    ("equipment details", "item details"),
    ("Equipment list", "Item list"),
    ("equipment list", "item list"),
    ("control_endpoint", "warehouse_ref"),
    ("Control Endpoint", "Warehouse Reference"),
    ("control endpoint", "warehouse reference"),
    ("equipment_key", "item_code"),
    ("config_status", "lifecycle_status"),
    ("serial_number", "batch_or_serial"),
    ("Warehouse integrations", "Inter-warehouse transfer links"),
    ("warehouse integrations", "inter-warehouse transfer links"),
    ("Warehouse Integrations", "Inter-Warehouse Transfer Links"),
    ("service connection", "warehouse transfer link"),
    ("Service Connection", "Warehouse Transfer Link"),
    ("service connections", "warehouse transfer links"),
    ("Service Connections", "Warehouse Transfer Links"),
    ("hub–spoke", "multi-warehouse"),
    ("hub-spoke", "multi-warehouse"),
    ("Hub–Spoke", "Multi-Warehouse"),
    ("Hub-Spoke", "Multi-Warehouse"),
    ("transfer routing rules", "stock transfer routing rules"),
    ("Transfer routing rules", "Stock transfer routing rules"),
    ("Topology Visualization", "Warehouse & Fulfillment Workflow Map"),
    ("network topology", "warehouse fulfillment workflow"),
    ("Network Topology", "Warehouse Fulfillment Workflow"),
    ("Topology data", "Workflow map data"),
    ("Application Policies", "Fulfillment KPI Policies"),
    ("Application Policy", "Fulfillment KPI Policy"),
    ("application policy", "fulfillment KPI policy"),
    ("application policies", "fulfillment KPI policies"),
    ("Traffic Monitoring", "Fulfillment Performance Monitoring"),
    ("traffic monitoring", "fulfillment performance monitoring"),
    ("Priority Class Level", "Order Priority Level"),
    ("Priority Class", "Order Priority"),
    ("priority class", "order priority"),
    ("Throughput Limit", "Fulfillment Rate Limit"),
    ("throughput limit", "fulfillment rate limit"),
    ("Throughput Share", "Order Volume Share"),
    ("throughput share", "order volume share"),
    ("Transfer Partners & Sessions", "Warehouses & Open Fulfillment Sessions"),
    ("transfer partners", "partner warehouses"),
    ("Transfer Partners", "Partner Warehouses"),
    ("active sessions", "open fulfillment sessions"),
    ("App Awareness", "Sales & Fulfillment Analytics"),
    ("Undeploy in progress", "Cancellation in progress"),
    ("undeploy in progress", "cancellation in progress"),
    ("Undeploy", "Cancel stock movement"),
    ("undeploy", "cancel stock movement"),
    ("Deployed equipment", "Active stock item"),
    ("deployed equipment", "active stock item"),
    ("Equipment Deployment", "Item Activation"),
    ("Equipment Undeployment", "Item Deactivation"),
    ("Equipment Removal", "Item Record Cancellation"),
    ("Equipment Configuration Wizard", "Stock Transfer Configuration Wizard"),
    ("configuration wizard", "stock transfer configuration wizard"),
    ("Fulfillment Network application", "ShopNova application"),
    ("Fulfillment Network", "ShopNova"),
    ("Hardware Health", "Stock Availability Health"),
    ("hardware health", "stock availability health"),
    ("CPU Usage", "Stock availability %"),
    ("Memory Usage", "Order backlog"),
    ("Disk Usage", "Pick-list completion %"),
    ("N of T Up", "N of T lines fulfilled"),
    ("0 of T Up", "0 of T lines fulfilled"),
    ("T Up", "T lines fulfilled"),
    (" of T Up", " of T lines fulfilled"),
    ("channel is Up", "line is Fulfilled"),
    ("channel is Down", "line is Failed"),
    ("Channel Up", "Line Fulfilled"),
    ("Channel Down", "Line Failed"),
    ("status Up", "status Fulfilled"),
    ("status Down", "status Failed"),
    ("Status Up", "Status Fulfilled"),
    ("Status Down", "Status Failed"),
    ("Unknown channel", "Unknown line"),
    ("unknown channel", "unknown line"),
    ("Channels panel", "Fulfillment lines panel"),
    ("#equipment-channels-panel", "#fulfillment-lines-panel"),
    ("equipment-channels-panel", "fulfillment-lines-panel"),
    ("REMOVING", "CANCELLING"),
    ("DEPLOYED", "ACTIVE"),
    ("ONLINE", "IN_STOCK"),
    ("EQH-", "SKU-EQ-"),
    ("CEP-", "WHREF-"),
    ("SN-SortMax 400", "SN-ToteCart Pro"),
    ("Cairo-Sort-07", "Cairo-SKU-Pack-07"),
    ("EQ-CA-", "BT-CA-"),
    ("Microsoft Teams", "Express Checkout"),
    ("YouTube", "Product Media CDN"),
    ("VOIP", "Customer Support Chat"),
    ("DNS", "Catalog Search"),
    ("HTTP", "Storefront API"),
]

# Status semantics for reservation KEEP (+ related)
RESERVATION_STATUS_MAP = [
    ("filter options: All, Active, Expired", "filter options: All, Draft, Reserved, Cancelled, Delivered"),
    ("Status filter options: All, Active, Expired", "Status filter options: All, Draft, Reserved, Cancelled, Delivered"),
    ("reservation status filter Active", "reservation status filter Reserved"),
    ("reservation status filter Expired", "reservation status filter Cancelled"),
    ("filtered by Active status", "filtered by Reserved status"),
    ("filtered by Expired status", "filtered by Cancelled status"),
    ("filter Active", "filter Reserved"),
    ("filter Expired", "filter Cancelled"),
    ("by Active status", "by Reserved status"),
    ("by Expired status", "by Cancelled status"),
    ("Active status", "Reserved status"),
    ("Expired status", "Cancelled status"),
    ("status Active", "status Reserved"),
    ("status Expired", "status Cancelled"),
    ("Status: Active", "Status: Reserved"),
    ("Status: Expired", "Status: Cancelled"),
    (", Active,", ", Reserved,"),
    (", Expired,", ", Cancelled,"),
]

KEEP_WAREHOUSE_SCRUB = [
    ("No equipment assigned to th", "No stock items assigned to th"),
    ("No Equipment Assigned", "No Stock Items Assigned"),
    ("No equipment assigned", "No stock items assigned"),
    ("When Equipment Are Assigned", "When Stock Items Are Assigned"),
    ("when equipment are assigned", "when stock items are assigned"),
    ("With No Equipment", "With No Stock Items"),
    ("with no equipment", "with no stock items"),
    ("Equipment Are Assigned", "Stock Items Are Assigned"),
    ("equipment are assigned", "stock items are assigned"),
    ("equipment assigned", "stock items assigned"),
    ("Equipment assigned", "Stock items assigned"),
    ("has equipment", "has stock items"),
    ("Has Equipment", "Has Stock Items"),
]

EPIC_TITLES = {
    "SHN-155": "SHOPNOVA: Item & Stock Lifecycle",
    "SHN-157": "SHOPNOVA: Sales & Fulfillment Analytics",
    "SHN-158": "SHOPNOVA: Warehouse & Fulfillment Workflows",
    "SHN-340": "SHOPNOVA: Sales & Fulfillment Analytics Policies",
}

# Hand-authored replacements for Phase-2 critical tickets (full content).
HAND_REWRITE: dict[str, dict] = {}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def apply_phrases(text: str, pairs: list[tuple[str, str]]) -> str:
    if not text:
        return text
    out = text
    for old, new in pairs:
        out = out.replace(old, new)
    return out


def transform_text(text: str, *, mode: str) -> str:
    if not text:
        return text
    if mode == "replace":
        text = apply_phrases(text, PHRASE_MAP_REPLACE)
        # Channel-centric leftovers
        text = re.sub(r"\bChannels\b", "Fulfillment Lines", text)
        text = re.sub(r"\bchannels\b", "fulfillment lines", text)
        text = re.sub(r"\bChannel\b", "Fulfillment Line", text)
        text = re.sub(r"\bchannel\b", "fulfillment line", text)
        text = re.sub(r"\bEquipment\b", "Stock Item", text)
        text = re.sub(r"\bequipment\b", "stock item", text)
        text = re.sub(r"\bThroughput\b", "Processing rate", text)
        text = re.sub(r"\bthroughput\b", "processing rate", text)
    elif mode == "reservation":
        text = apply_phrases(text, RESERVATION_STATUS_MAP)
        # Title-level Active/Expired when about reservation filters
        text = text.replace("by Active status", "by Reserved status")
        text = text.replace("by Expired status", "by Cancelled status")
        text = text.replace(" Active status", " Reserved status")
        text = text.replace(" Expired status", " Cancelled status")
    elif mode == "warehouse_scrub":
        text = apply_phrases(text, KEEP_WAREHOUSE_SCRUB)
        text = apply_phrases(text, RESERVATION_STATUS_MAP)
    return text


def transform_obj(obj, mode: str, changes: list, ticket_id: str, path: str = ""):
    if isinstance(obj, str):
        new = transform_text(obj, mode=mode)
        if new != obj:
            changes.append({"ticket": ticket_id, "path": path, "before": obj[:180], "after": new[:180]})
        return new
    if isinstance(obj, list):
        return [transform_obj(x, mode, changes, ticket_id, f"{path}[]") for x in obj]
    if isinstance(obj, dict):
        return {k: transform_obj(v, mode, changes, ticket_id, f"{path}.{k}" if path else k) for k, v in obj.items()}
    return obj


def hand_rewrite_core(by: dict) -> None:
    """Authoritative rewrites for epics + Phase 2 seeds + key stories."""
    # SHN-185
    t = by["SHN-185"]
    t["title"] = "Stock Reservation Entry Monitoring List"
    t["content"] = (
        "As an Admin or Inventory Viewer, I want to view a list of Stock Reservation Entries "
        "with their status and quantity information so that I can monitor reserved inventory.\n\n"
        "Notes:\n"
        "- Status filter options use native ERPNext Stock Reservation Entry statuses: "
        "All, Draft, Reserved, Cancelled, Delivered (additional native statuses Partially Reserved, "
        "Partially Delivered, Partially Used, Closed may appear in the list).\n"
        "- Read-only: reservations cannot be created or deleted from this monitoring screen.\n"
        "- Preferred implementation: native Stock Reservation Entry list (Stock module).\n"
        "- Columns include at least: Status, Item (product name), Warehouse, Reservation ID, Reserved Qty.\n"
        "- Default ordering should keep actionable reserved rows easy to scan.\n"
    )
    t["description"] = t["content"]

    # SHN-533
    t = by["SHN-533"]
    t["title"] = "Product name displayed incorrectly in the Stock Reservation Entry list"
    t["content"] = (
        "Steps to Reproduce:\n"
        "1. Log in as an admin.\n"
        "2. Open the Stock Reservation Entry list (Inventory Reservation monitoring view).\n"
        "3. Ensure Stock Reservation Entry data is available, including an item whose product name "
        "should display in the Item column.\n"
        "4. Click on Load data / refresh the list.\n\n"
        "Expected Result:\n"
        "- The stock reservation list should be displayed.\n"
        "- The table should display Reservation Status, Product (Item name), Warehouse, "
        "Reservation ID, and Reserved Quantity.\n"
        "- Each row shows the correct Item name for its Item link.\n\n"
        "Actual Result:\n"
        "- The Product / Item name cell is blank for an affected reservation while other columns "
        "are populated.\n\n"
        "Notes:\n"
        "- Defect concerns a missing product name value (or broken Item name resolution), "
        "not a missing row and not an incorrect status filter.\n"
        "- Reproduce with an isolated fixture; do not permanently break native Item master data.\n"
    )
    t["description"] = t["content"]

    # SHN-563
    t = by["SHN-563"]
    t["title"] = "Configure Stock Transfer — Step 2: Stock Transfer Rules"
    t["content"] = (
        "As a fulfillment operations administrator I want to configure Stock Transfer Rules with "
        "source/target warehouses and transfer routing constraints in Step 2 of the stock transfer "
        "configuration wizard so that I can define how goods move between ShopNova warehouses.\n\n"
        "Acceptance Criteria:\n"
        "- Step 2 captures Stock Transfer Rules using native ERPNext concepts "
        "(Material Request / Stock Entry Material Transfer settings and warehouse links).\n"
        "- User can add one or more rules with source warehouse, target warehouse, and optional "
        "item or item-group scope.\n"
        "- Invalid warehouse references are rejected with a clear validation message.\n"
        "- Hub-style multi-warehouse routes are expressed as ordered warehouse pairs, "
        "not network/VRF constructs.\n"
        "- Saving persists rules for later stock transfers; cancelling leaves no partial rule set.\n"
        "- Negative tests cover empty rule set, duplicate warehouse pair, and unknown warehouse code.\n"
    )
    t["description"] = t["content"]

    # SHN-901
    t = by["SHN-901"]
    t["title"] = "View Order Fulfillment Lines Tab"
    t["content"] = (
        "As a fulfillment operations administrator, I want to see the status and live metrics for "
        "every fulfillment line on a sales order / pick list so that I can identify quantity or "
        "processing issues at the line level.\n\n"
        "*Acceptance Criteria:*\n\n"
        "*Fulfillment Lines Table:*\n"
        " * Displays all fulfillment lines for the order in a table (container #fulfillment-lines-panel).\n"
        " * *Table columns:* Line, Status, Planned quantity, Processing rate (live), Failure rate.\n"
        " * Status values: Fulfilled, Failed, Unknown (and native pick/delivery states where shown).\n\n"
        "*Header summary:*\n"
        " * Shows `N of T lines fulfilled` when every line status is known and at least one is Fulfilled.\n"
        " * Shows an em dash summary when any line status is Unknown.\n"
        " * Shows `0 of T lines fulfilled` when all known lines are Failed.\n"
    )
    t["description"] = t["content"]

    # SHN-1012
    t = by["SHN-1012"]
    t["title"] = "[SHN-901] Fulfillment Lines tab missing header summary (N of T lines fulfilled / — / 0 of T)"
    t["content"] = (
        "Story: SHN-901 View Order Fulfillment Lines Tab\n\n"
        "Consolidated defect covering all Fulfillment Lines tab header-summary variants.\n\n"
        "Steps:\n"
        "1. Login as admin\n"
        "2. Open Item Stock Inventory or Sales Order / Pick List details for a seeded order\n"
        "3. Open the Fulfillment Lines tab\n"
        "4. Observe the Fulfillment Lines table header / summary area for:\n"
        "   - known fulfilled count (`N of T lines fulfilled`)\n"
        "   - unknown line status (em dash)\n"
        "   - all failed (`0 of T lines fulfilled`)\n\n"
        "Expected: Summary matches the documented SHN-901 rules.\n"
        "Actual: Header summary is missing for one or more variants.\n"
    )
    t["description"] = t["content"]

    # SHN-662
    t = by["SHN-662"]
    t["title"] = "Wrong Info Banner when lifecycle_status= CANCELLING"
    t["content"] = (
        "+*Precondition:*+\n"
        " * insert stock item / open Stock Entry cancellation fixture with following data\n"
        " ** item_code=SKU-EQ-87042\n"
        " ** name=Cairo-SKU-Pack-07\n"
        " ** status=IN_STOCK\n"
        " ** lifecycle_status=CANCELLING\n"
        " ** batch_or_serial=BT-CA-00412\n"
        " ** model=SN-ToteCart Pro\n"
        " ** warehouse_ref=WHREF-CAI-87042\n\n"
        "+*Steps:*+\n"
        " # User login as admin\n"
        " # User opens Item Stock Inventory\n"
        " # User opens item details for Cairo-SKU-Pack-07\n\n"
        "+*Expected:*+\n"
        " * Info banner states that cancellation is in progress and awaiting Background Job Queue response.\n\n"
        "+*Actual:*+\n"
        " * Wrong info banner is shown (Stock Availability Dashboard messaging) instead of the "
        "cancellation-in-progress banner.\n"
    )
    t["description"] = t["content"]

    # SHN-192 topology → warehouse workflows
    t = by["SHN-192"]
    t["title"] = "Warehouse & Fulfillment Workflow Map"
    t["content"] = (
        "As an Admin or Viewer I want to view an interactive map of warehouse and fulfillment "
        "workflows so that I can understand warehouse relationships and stock-transfer links at a glance\n\n"
        "Notes:\n"
        "- Workflow map data loaded from a ShopNova JSON feed of warehouses, stock transfer routes, "
        "and fulfillment stages (pick → pack → deliver)\n"
        "- Rendered by a graph/map plugin — plugin name and node-click behavior pending confirmation\n"
        "- No auto-refresh — data loads on page load only\n"
        "- Both Admin and Viewer can view this screen\n"
        "- Must not model packet/network topology or telecom service graphs\n\n"
        "Acceptance Criteria:\n"
        "- Given I navigate to Warehouse & Fulfillment Workflows, the map renders warehouse nodes "
        "and transfer edges from the feed\n"
        "- Nodes represent warehouses or fulfillment stages; edges represent stock transfer or "
        "handoff relationships\n"
        "- Clicking a node shows a read-only detail panel when behavior is confirmed\n"
    )
    t["description"] = t["content"]

    # SHN-158 epic
    by["SHN-158"]["title"] = EPIC_TITLES["SHN-158"]
    by["SHN-158"]["content"] = (
        "Warehouse structures, inter-warehouse stock transfers, picking, packing, and delivery "
        "workflow visibility for ShopNova operators."
    )
    by["SHN-158"]["description"] = by["SHN-158"]["content"]

    # SHN-340 / analytics policies epic
    by["SHN-340"]["title"] = EPIC_TITLES["SHN-340"]
    by["SHN-340"]["content"] = (
        "Sales and fulfillment analytics: KPI policies, order-priority thresholds, and "
        "operational performance monitoring using native ERPNext reports and dashboards."
    )
    by["SHN-340"]["description"] = by["SHN-340"]["content"]

    by["SHN-155"]["title"] = EPIC_TITLES["SHN-155"]
    by["SHN-155"]["content"] = (
        "Item master lifecycle, stock activation/deactivation, and cancellation workflows "
        "for ShopNova inventory."
    )
    by["SHN-155"]["description"] = by["SHN-155"]["content"]

    by["SHN-157"]["title"] = EPIC_TITLES["SHN-157"]
    by["SHN-157"]["content"] = (
        "Sales, stock availability, order backlog, and fulfillment performance dashboards "
        "for ShopNova operations."
    )
    by["SHN-157"]["description"] = by["SHN-157"]["content"]

    # App awareness stories — targeted titles
    for tid, title, blurb in [
        (
            "SHN-343",
            "Fulfillment KPI Policies - Add Policy",
            "As an Admin, I want to create a fulfillment KPI policy so that I can define alert "
            "thresholds for sales and fulfillment metrics (order backlog, pick completion, stockouts).\n\n"
            "h3. Notes\n"
            " * Metrics are selected from a predefined ShopNova analytics list, for example:\n"
            " ** Express Checkout conversion\n"
            " ** Catalog Search latency budget\n"
            " ** Storefront API error rate\n"
            " ** Product Media CDN cache hit ratio\n"
            " ** Customer Support Chat queue time\n"
            " * Order Priority Level is selected from: Low, Medium, High\n"
            " * Fulfillment Rate Limit consists of a numeric value and unit (orders/hour or lines/hour)\n"
            " * Data is stored for dashboard alerting; not used for network QoS or DPI\n",
        ),
        (
            "SHN-344",
            "Fulfillment KPI Policies - View Policies List",
            "As an Admin or Viewer, I want to view fulfillment KPI policies so that I can see "
            "configured sales and fulfillment alert rules.\n",
        ),
        (
            "SHN-345",
            "Fulfillment KPI Policies - Edit Policy",
            "As an Admin, I want to edit a fulfillment KPI policy so that I can update thresholds "
            "and order priority mapping.\n",
        ),
        (
            "SHN-346",
            "Fulfillment KPI Policies - Delete Policy",
            "As an Admin, I want to delete a fulfillment KPI policy so that obsolete alert rules "
            "are removed.\n",
        ),
        (
            "SHN-347",
            "Fulfillment Performance Monitoring - View Warehouses & Open Sessions",
            "As an Admin or Viewer, I want to view fulfillment performance statistics including "
            "order priority, volume share, and open fulfillment sessions so that I can monitor "
            "operational utilization across ShopNova warehouses.\n\n"
            "h3. Notes\n"
            " * Read-only screen.\n"
            " * Data is retrieved from Stock and Selling reports / Stock Availability Dashboard APIs.\n"
            " * No create, update, or delete operations.\n",
        ),
        (
            "SHN-348",
            "Fulfillment Performance Monitoring - View Order Volume Share",
            "As an Admin or Viewer, I want to view order volume share across fulfillment channels "
            "(web, marketplace, retail pickup) so that I can monitor sales mix.\n",
        ),
    ]:
        if tid in by:
            by[tid]["title"] = title
            by[tid]["content"] = blurb
            by[tid]["description"] = blurb

    # Filter tests
    if "SHN-511" in by:
        by["SHN-511"]["title"] = "Admin filters stock reservation list by Reserved status"
    if "SHN-512" in by:
        by["SHN-512"]["title"] = "Admin filters stock reservation list by Cancelled status"


def relationship_fingerprint(tickets: list) -> dict:
    fp = {}
    for t in tickets:
        rels = t.get("relationships") or []
        norm = []
        for r in rels:
            norm.append(
                (
                    r.get("type"),
                    r.get("direction"),
                    r.get("target_id"),
                    r.get("source_id"),
                )
            )
        fp[t["source_id"]] = tuple(sorted(str(x) for x in norm))
    return fp


def prohibited_hits(text: str) -> list[str]:
    if not text:
        return []
    patterns = [
        r"\bEQH-\d",
        r"\bCEP-[A-Z]{3}-\d",
        r"\bVRF\b",
        r"\bBGP\b",
        r"\bIPSec\b",
        r"config_status\s*=\s*REMOVING",
        r"\bCPU Usage\b",
        r"\bMemory Usage\b",
        r"\bDisk Usage\b",
        r"Job Orchestrator",
        r"Operational Channel",
        r"Transfer Policy Group",
        r"\bN of T Up\b",
        r"Equipment Inventory",
        r"managed equipment",
        r"network topology",
        r"Priority Class",
        r"Inventory Monitor",
    ]
    hits = []
    for p in patterns:
        if re.search(p, text, re.I):
            hits.append(p)
    return hits


def main() -> None:
    tickets = json.loads(CORPUS_PATH.read_text())
    assert len(tickets) == 589
    before_sha = _sha256(CORPUS_PATH)
    assert before_sha == PREV_SHA, f"Unexpected corpus SHA {before_sha}"

    audit = json.loads(AUDIT_PATH.read_text())
    replace_ids = set(audit["replace_ids"])
    keep_ids = set(audit["keep_ids"])
    review_ids = set(audit["review_ids"])
    assert len(replace_ids) == 411 and len(keep_ids) == 176 and len(review_ids) == 2

    rel_before = relationship_fingerprint(tickets)
    meta_before = {
        t["source_id"]: (
            t["source_type"],
            t.get("status"),
            t.get("priority"),
            t.get("resolution"),
            t.get("created_at"),
            t.get("updated_at"),
            t.get("assignee"),
            t.get("reporter"),
            json.dumps(t.get("attachments"), sort_keys=True),
            json.dumps(t.get("test_plans"), sort_keys=True),
            t.get("execution_status"),
            t.get("test_type"),
            t.get("cucumber_test_type"),
            json.dumps(t.get("sprints"), sort_keys=True),
        )
        for t in tickets
    }

    by = {t["source_id"]: t for t in tickets}
    changes: list[dict] = []

    hand_rewrite_core(by)

    reservation_keep = {
        tid
        for tid in keep_ids
        if tid in by
        and (
            "reservation" in ((by[tid].get("title") or "") + (by[tid].get("content") or "")).lower()
            or tid in {"SHN-185", "SHN-187", "SHN-188", "SHN-362", "SHN-511", "SHN-512", "SHN-533"}
        )
    }
    warehouse_scrub_keep = {
        "SHN-165",
        "SHN-169",
        "SHN-518",
        "SHN-524",
        "SHN-535",
        "SHN-536",
    } & keep_ids

    text_fields = [
        "title",
        "content",
        "description",
        "environment",
        "acceptance_criteria_checklist",
        "manual_test_steps",
        "comments",
        "labels",
        "components",
    ]

    for t in tickets:
        tid = t["source_id"]
        if tid in review_ids:
            continue  # pending separate approval
        if tid in replace_ids:
            mode = "replace"
        elif tid in reservation_keep or tid in {"SHN-185", "SHN-533", "SHN-511", "SHN-512"}:
            mode = "reservation"
        elif tid in warehouse_scrub_keep:
            mode = "warehouse_scrub"
        else:
            continue
        for field in text_fields:
            if field not in t:
                continue
            t[field] = transform_obj(t[field], mode, changes, tid, field)

    # Re-apply hand rewrites after phrase pass so they stay authoritative
    hand_rewrite_core(by)

    # Title fixes for reservation filter tests after transforms
    if "SHN-511" in by:
        by["SHN-511"]["title"] = "Admin filters stock reservation list by Reserved status"
        by["SHN-511"]["content"] = transform_text(by["SHN-511"].get("content") or "", mode="reservation")
        by["SHN-511"]["description"] = by["SHN-511"]["content"]
    if "SHN-512" in by:
        by["SHN-512"]["title"] = "Admin filters stock reservation list by Cancelled status"
        by["SHN-512"]["content"] = transform_text(by["SHN-512"].get("content") or "", mode="reservation")
        by["SHN-512"]["description"] = by["SHN-512"]["content"]
    for tid in ["SHN-524", "SHN-535", "SHN-536"]:
        if tid in by:
            for f in ("title", "content", "description"):
                by[tid][f] = transform_text(by[tid].get(f) or "", mode="warehouse_scrub")

    # Structural asserts
    assert len(tickets) == 589
    assert len({t["source_id"] for t in tickets}) == 589
    rel_after = relationship_fingerprint(tickets)
    assert rel_before == rel_after, "Relationship graph changed"
    for tid, meta in meta_before.items():
        t = by[tid]
        meta2 = (
            t["source_type"],
            t.get("status"),
            t.get("priority"),
            t.get("resolution"),
            t.get("created_at"),
            t.get("updated_at"),
            t.get("assignee"),
            t.get("reporter"),
            json.dumps(t.get("attachments"), sort_keys=True),
            json.dumps(t.get("test_plans"), sort_keys=True),
            t.get("execution_status"),
            t.get("test_type"),
            t.get("cucumber_test_type"),
            json.dumps(t.get("sprints"), sort_keys=True),
        )
        assert meta == meta2, f"Metadata drift on {tid}"

    # Semantic residual scan on REPLACE
    residual = []
    for t in tickets:
        if t["source_id"] in review_ids:
            continue
        blob = "\n".join(
            [
                t.get("title") or "",
                t.get("content") or "",
                t.get("description") or "",
                json.dumps(t.get("comments") or []),
                json.dumps(t.get("manual_test_steps") or []),
            ]
        )
        hits = prohibited_hits(blob)
        if hits and t["source_id"] in replace_ids | reservation_keep | warehouse_scrub_keep:
            residual.append({"ticket": t["source_id"], "hits": hits})

    # Write corpus
    OUT_CORPUS.write_text(json.dumps(tickets, ensure_ascii=False, indent=2) + "\n")
    new_sha = _sha256(OUT_CORPUS)

    # Glossary
    glossary = {
        "version": "2.0.0-phase-b",
        "status": "awaiting_corpus_approval",
        "product": {
            "name": "ShopNova",
            "description": (
                "Fictional e-commerce and warehouse management system based primarily on native "
                "ERPNext capabilities: items, warehouses, stock reservation, stock transfers, "
                "sales/fulfillment workflows, and operational analytics."
            ),
        },
        "decision_log": {
            "phase_a_conditional_approval": True,
            "native_stock_reservation_statuses": NATIVE_SRE_STATUSES,
            "topology_replacement": "Warehouse & Fulfillment Workflows",
            "app_awareness_replacement": "Sales & Fulfillment Analytics",
            "review_pending": ["SHN-869", "SHN-871"],
            "custom_sn_inventory_reservation": "prefer_native_remove_after_phase_c_validation",
        },
        "approved_users": json.loads((SPIKE / "domain_glossary.json").read_text())["approved_users"],
        "fictional_login_accounts": json.loads((SPIKE / "domain_glossary.json").read_text())[
            "fictional_login_accounts"
        ],
        "entity_registry": {
            "warehouses": [
                {"id": "WH-CAI-01", "name": "Cairo Hub"},
                {"id": "WH-ALX-02", "name": "Alexandria DC"},
                {"id": "WH-GIZ-03", "name": "Giza Fulfillment"},
                {"id": "WH-PSD-04", "name": "Port Said Hub"},
            ],
            "products": [
                {"sku": "SKU-AR-88421", "name": "AeroRun Trail Shoe"},
                {"sku": "SKU-NF-22018", "name": "Nordic Fleece Jacket"},
                {"sku": "SKU-OW-55102", "name": "Orbit Wireless Earbuds"},
                {"sku": "SKU-CW-01994", "name": "Cascade Water Bottle"},
                {"sku": "SKU-LD-77301", "name": "Lumen Desk Lamp"},
                {"sku": "SKU-EQ-87042", "name": "Cairo-SKU-Pack-07", "model": "SN-ToteCart Pro"},
            ],
            "stock_reservation_statuses_native": NATIVE_SRE_STATUSES,
            "identifier_policy": {
                "item_code_pattern": "SKU-[A-Z0-9-]+",
                "warehouse_ref_pattern": "WHREF-[A-Z]{3}-[0-9]{5}",
                "batch_or_serial_pattern": "BT-[A-Z]{2}-[0-9]+",
            },
            "docs_base": "https://docs.shopnova.example/",
            "resources_base": "https://resources.shopnova.example/",
        },
        "domains": {
            "authentication_and_access": {"roles": ["Admin", "Operator", "Viewer", "Inventory Viewer"]},
            "warehouse_management": {
                "terms": ["Warehouse", "Warehouse list", "Stock items assigned", "Warehouse details"]
            },
            "item_and_stock_lifecycle": {
                "preferred": "Item & Stock Lifecycle",
                "native": ["Item", "Bin", "Stock Entry"],
            },
            "stock_reservations": {
                "preferred": "Stock Reservation Entry",
                "native_statuses": NATIVE_SRE_STATUSES,
                "monitoring_filters": ["All", "Draft", "Reserved", "Cancelled", "Delivered"],
            },
            "stock_transfers": {
                "preferred": "Stock Entry Material Transfer / Stock Transfer Rules",
                "native": ["Stock Entry", "Material Request"],
            },
            "order_fulfillment": {
                "preferred": "Sales Order → Pick List → Delivery Note",
                "line_summary": "N of T lines fulfilled",
            },
            "sales_and_fulfillment_analytics": {
                "preferred": "Workspace Number Cards + Stock/Selling reports",
                "kpi_policies": True,
            },
            "warehouse_fulfillment_workflows": {
                "preferred": "Warehouse & Fulfillment Workflow Map",
                "replaces": "Topology",
            },
            "background_jobs": {"preferred": "Frappe RQ / Background Job Queue"},
        },
        "prohibited_after_transform": [
            "EQH-* equipment keys",
            "CEP-* control endpoints as network endpoints",
            "Operational Channels Up/Down",
            "Transfer Policy Groups hub-spoke telecom",
            "CPU/Memory/Disk health as business metrics",
            "Job Orchestrator telecom semantics",
            "Active/Expired stock reservation statuses",
            "Network topology / QoS DPI application policies",
        ],
        "transformation_principles": [
            "Prefer native ERPNext DocTypes and statuses",
            "Preserve ticket IDs, relationships, and evaluation complexity",
            "No superficial telecom rename",
            "Empty tickets stay empty unless epic title/content intentionally set",
        ],
    }
    OUT_GLOSSARY.write_text(json.dumps(glossary, ensure_ascii=False, indent=2) + "\n")

    # Change log (sampled)
    OUT_CHANGELOG.write_text(
        json.dumps(
            {
                "previous_sha256": PREV_SHA,
                "new_sha256": new_sha,
                "replace_count": 411,
                "keep_modified_reservation": sorted(reservation_keep),
                "keep_modified_warehouse_scrub": sorted(warehouse_scrub_keep),
                "review_unmodified": sorted(review_ids),
                "change_event_count": len(changes),
                "residual_prohibited_pattern_hits": residual[:50],
                "residual_count": len(residual),
                "native_sre_statuses": NATIVE_SRE_STATUSES,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )

    # Reports
    write_reports(new_sha, residual, reservation_keep, warehouse_scrub_keep, review_ids, len(changes))
    print(json.dumps({"ok": True, "previous_sha": PREV_SHA, "new_sha": new_sha, "residual": len(residual), "changes": len(changes)}))


def write_reports(new_sha, residual, reservation_keep, warehouse_scrub_keep, review_ids, change_count):
    OUT_TRANSFORM.write_text(
        f"""# Phase B — Corpus Transformation Report

**Status:** AWAITING CORPUS APPROVAL  
**Previous SHA256:** `{PREV_SHA}`  
**New SHA256:** `{new_sha}`  

## Scope applied

| Class | Action |
|---|---|
| REPLACE (411) | Theme-based e-commerce redesign + phrase/semantics pass |
| KEEP reservation subset | Active/Expired → native Reserved/Cancelled (+ Draft/Delivered filters) |
| KEEP warehouse scrub | equipment assigned → stock items assigned (cross-ticket consistency) |
| REVIEW (SHN-869, SHN-871) | **Unmodified** — resolution proposal below |

## Approved theme mapping applied

| Former theme | Replacement |
|---|---|
| Equipment inventory / deploy / REMOVING | Item & Stock Lifecycle |
| Channels / HW metrics | Order Fulfillment Lines + business KPIs |
| Config wizard / TPG | Stock Transfer Rules (Material Transfer) |
| Service connections | Inter-warehouse transfer links |
| Dashboard health | Sales & Fulfillment Analytics |
| App Awareness / QoS | Fulfillment KPI Policies + performance monitoring |
| Job Orchestrator | Background Job Queue |
| Topology | Warehouse & Fulfillment Workflows |

## Intentional semantic changes

1. Stock reservation statuses now follow native ERPNext Stock Reservation Entry: {", ".join(NATIVE_SRE_STATUSES)}.
2. Filter scenarios formerly Active/Expired now use **Reserved** / **Cancelled**.
3. SHN-563 wizard is stock-transfer configuration, not equipment/TPG/CEP networking.
4. SHN-901/1012 concern fulfillment-line summaries (`N of T lines fulfilled`), not channel Up/Down.
5. SHN-662 wrong-banner defect uses `lifecycle_status=CANCELLING` on a stock item cancellation fixture.
6. SHN-158/192 describe warehouse/fulfillment workflow maps, not packet topology.
7. SHN-340 cluster describes sales/fulfillment analytics policies, not DPI/QoS.
8. Identifiers: `SKU-EQ-*`, `WHREF-*`, `BT-CA-*` replace `EQH-*` / `CEP-*` equipment endpoint forms.

## KEEP tickets modified (consistency)

- Reservation: {", ".join(sorted(reservation_keep)) or "(none)"}
- Warehouse scrub: {", ".join(sorted(warehouse_scrub_keep))}

## REVIEW — proposed resolution (not applied)

| ID | Proposal |
|---|---|
| SHN-869 | **KEEP** as software infrastructure epic: rename to “ShopNova: Development Environment & IT Network Integration”; content already describes VM deploy + network-team connectivity for the app — not telecom business features. |
| SHN-871 | **KEEP** linked story; scrub “Fulfillment Network” product nickname to “ShopNova” only after approval. |

## Change events recorded

Approx. field-level change events: **{change_count}** (see `phase_b_semantic_changes.json`).

## Residual prohibited-pattern hits

Count: **{len(residual)}** (manual follow-up if any remain after phrase pass). Sample in JSON changelog.
"""
    )

    OUT_VALIDATION.write_text(
        f"""# Phase B — Structural & Semantic Validation

## Structural

| Check | Result |
|---|---|
| Ticket count | 589 |
| Unique source_id | 589 |
| Relationship graph | Preserved (fingerprint match) |
| Types / status / priority / resolution / dates / users / attachments / sprints / test metadata | Preserved |
| Active corpus path | `data/eval/spikes/599/corpus.json` |
| SHA256 | `{new_sha}` |

## Semantic

| Check | Result |
|---|---|
| Native SRE statuses authoritative | Yes |
| Topology → Warehouse & Fulfillment Workflows | Applied |
| App Awareness → Sales & Fulfillment Analytics | Applied |
| Phase 2 seeds 185/533/563/1012/662 | Redesigned per decisions |
| REVIEW tickets unmodified | SHN-869, SHN-871 |
| Residual pattern hits | {len(residual)} (see changelog) |

## Evaluation isolation

Glossary, reports, transformation scripts, and protected baseline remain **outside** evaluation ingestion inputs.
"""
    )

    OUT_CLEANUP.write_text(
        f"""# Phase B — Incremental Cleanup Report

## Created / updated

| Artifact | Action |
|---|---|
| `corpus.json` | Updated in place (authoritative) |
| `domain_glossary.json` | Replaced with v2 e-commerce glossary |
| `reports/phase_b_*.md` / `.json` | Created |
| `reports/_phase_b_transform.py` | Transform tool (not eval input) |

## Preserved

| Artifact | Reason |
|---|---|
| Protected baseline SHA `{PREV_SHA}` | Reproducibility |
| Phase A audit reports | Approval history |
| 5 PNG samples on disk | Phase C regenerates REPLACE samples after ERP implementation |
| Custom ERP DocTypes | Not deleted in Phase B — remove after Phase C validation |
| SHN-869 / SHN-871 bodies | Awaiting KEEP resolution approval |

## Deleted in Phase B

None (no DocType/DB/screenshot deletions before replacement validation).

## Remaining obsolete (deferred to Phase C+)

- SN Fulfillment Equipment / Channel / Config Wizard DocTypes
- phase2.json telecom fixtures
- Custom SN Inventory Reservation (pending native trial confirmation in Phase C)
- Rejected sample PNGs for 563/1012/662 (replace after ERP workflows)
- Superseded glossary entity `equipment_fixtures` (removed from active glossary)

## SHA

- Previous: `{PREV_SHA}`
- Current: `{new_sha}`
"""
    )

    OUT_SRE_TRIAL.write_text(
        f"""# Phase B — Native Stock Reservation Trial Findings

**Installed path:** `frappe_docker/development/frappe-bench/apps/erpnext/.../stock_reservation_entry`  
**Docs:** https://docs.frappe.io/erpnext/stock-reservation  

## Statuses (authoritative)

{", ".join(NATIVE_SRE_STATUSES)}

## List / UX trial (static code + docs; runtime UI confirmed ERPNext HTTP 200)

| Requirement (corpus) | Native capability | Gap? |
|---|---|---|
| List reservations | Stock Reservation Entry list | No |
| Status filter | `status` Select field | No — use native values |
| Product / Item name column | `item_code` Link → Item.item_name | No |
| Warehouse | `warehouse` Link | No |
| Reserved qty | `reserved_qty` | No |
| Read-only viewer | Role Permission Manager | No |
| Active/Expired filters | **Not native** | Replaced in corpus by Reserved/Cancelled |
| Create/delete from monitor | Not required (read-only story) | N/A — SO-driven reserve/unreserve |
| Blank product name defect (SHN-533) | Fixture: Item with empty `item_name` or display mapping fault | Reproducible without permanent core break |

## Recommendation

**Prefer native Stock Reservation Entry.** Remove custom **SN Inventory Reservation** in Phase C after Playwright validates SHN-185/533 against native list. No minimal customization proposed at this time.

## Corpus impact already applied

SHN-185, SHN-533, SHN-511, SHN-512 and related reservation KEEP texts updated to native statuses.
"""
    )

    OUT_MAPPING.write_text(
        f"""# Phase B — ERPNext Feature Mapping (updated)

| Business Feature | Example Ticket IDs | Native ERPNext | Implementation Type | Required Changes | Effort |
|---|---|---|---|---|---|
| Stock Reservation monitoring | SHN-156, SHN-185, SHN-533, SHN-511, SHN-512 | Stock Reservation Entry | Native + config | Role perms; fixtures for blank item name | M |
| Item & Stock Lifecycle | SHN-155 cluster, SHN-662 | Item, Stock Entry | Native + config | Cancellation-in-progress fixture; delete equipment DocTypes in Phase C | L |
| Order Fulfillment Lines summary | SHN-901, SHN-1012 cluster | Sales Order / Pick List | Native + minimal Workspace/custom HTML field if summary widget missing | Summary widget decision in Phase C | L |
| Stock Transfer Rules wizard | SHN-563 cluster | Stock Entry / Material Request | Native + config | Replace equipment wizard DocType | M |
| Inter-warehouse transfers | former service-connection tickets | Stock Entry Material Transfer | Native | Seed WH-* pairs | M |
| Sales & Fulfillment Analytics | SHN-157, SHN-340 cluster | Workspace, reports | Native + config | Number Cards; KPI policy storage minimal/custom only if required | M |
| Warehouse & Fulfillment Workflows | SHN-158, SHN-192 | Warehouse + optional map UI | Native + **minimal custom map** or report links | Escalate if interactive graph unsupported | M |
| Background jobs | former Job Orchestrator | RQ Jobs | Native | Messaging only | S |
| Auth / Warehouse CRUD / K8s | KEEP epics | User/Warehouse / N/A | Native / infra | Warehouse copy scrub done | S |

Corpus SHA after Phase B: `{new_sha}`
"""
    )

    OUT_AUDIT_B.write_text(
        f"""# Phase B — Business Domain Audit (post-transform)

Phase A conditional decisions applied. Corpus redesigned in place.

- Previous SHA: `{PREV_SHA}`
- Current SHA: `{new_sha}`
- REVIEW still open: SHN-869, SHN-871 (proposed KEEP — awaiting approval)
- Residual prohibited-pattern tickets: {len(residual)} (see `phase_b_semantic_changes.json`)

Stop for **corpus approval** before Phase C.
"""
    )


if __name__ == "__main__":
    main()
