#!/usr/bin/env python3
"""Step 1 corpus finalize for spike #599.

Surgical text/title rewrites only. Preserves source_id, source_type,
relationships, statuses, priorities, resolutions, comments, attachments,
and empty content/description pairs.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

SPIKE = Path(__file__).resolve().parents[1]
CORPUS = SPIKE / "corpus.json"
BASELINE = Path(
    "/Users/oie/development/shopnova-erp/.protected_baselines/"
    "corpus.590b4e76.phase_a_freeze.json"
)
GLOSSARY = SPIKE / "domain_glossary.json"


def text_fields(ticket: dict) -> list[str]:
    return ["title", "content", "description"]


def scrub_text(s: str) -> str:
    if not s:
        return s
    out = s
    # Role / service naming
    replacements = [
        (r"\bNetwork engineer\b", "Fulfillment integration engineer"),
        (r"\bnetwork engineer\b", "fulfillment integration engineer"),
        (r"\bMonitoring Service\b", "Stock Availability API"),
        (r"\bmonitoring service\b", "Stock Availability API"),
        (r"\bmonitoring servi\b", "Stock Availability API"),
        (r"\bSystem Resources\b", "Stock Utilization"),
        (r"\bsystem resources\b", "stock utilization"),
        (r"\bSystem resource data\b", "Stock utilization data"),
        (r"\bhardware resource usage\b", "stock utilization metrics"),
        (r"\bverify hardware before configuration\b", "verify item attributes before configuration"),
        (r"\bHardware from\b", "Item attributes from"),
        (r"\bHardware And Configuration\b", "Item Attributes And Configuration"),
        (r"\bHardware and Configuration\b", "Item attributes and Configuration"),
        (r"\bHardware\b", "Item attributes"),
        (r"\bhardware\b", "item attributes"),
        # Lifecycle state language (item activation, not telecom deploy)
        (r"\bProvisioning and Removing State\b", "Activating and Deactivating State"),
        (r"\bProvisioning Timeout\b", "Activation Timeout"),
        (r"\bProvisioning in progress\b", "Activation in progress"),
        (r"\bProvisioning\b", "Activation"),
        (r"\bprovisioning\b", "activation"),
        (r"\bDeployed State\b", "Active State"),
        (r"\bFailed Deployment\b", "Failed Activation"),
        (r"\bRetry Deploy\b", "Retry Activation"),
        (r"\bDeploy Stock Item Configuration\b", "Activate Stock Item Configuration"),
        (r"\bReview and Deploy\b", "Review and Activate"),
        (r"\bSave & Deploy\b", "Save & Activate"),
        (r"\bdeployed\b", "active"),
        (r"\bDeployed\b", "Active"),
        (r"\bdeploying\b", "activating"),
        (r"\bDeploying\b", "Activating"),
        (r"\bdeployment in progress\b", "activation in progress"),
        (r"\bDeployment in progress\b", "Activation in progress"),
        (r"\bconfiguration successfully deployed\b", "configuration successfully activated"),
        (r"\buntil the stock item is deployed\b", "until the stock item is active"),
        (r"\bDiscovered State\b", "Imported State"),
        (r"\bDiscovered\b", "Imported"),
        (r"\bDetached State\b", "Unlinked State"),
        (r"\bDetached\b", "Unlinked"),
        (r"\bdetached\b", "unlinked"),
        (r"\bRemoving State\b", "Deactivating State"),
        (r"\bduring Removing\b", "during Deactivation"),
        (r"\bRemoving\b", "Deactivating"),
        # Resource metrics → stock utilization
        (r"\bCPU Utilization\b", "On-Hand Utilization"),
        (r"\bMemory Utilization\b", "Reserved Utilization"),
        (r"\bStorage Utilization\b", "Warehouse Capacity Utilization"),
        (r"\bCPU, Memory, and Storage\b", "On-Hand, Reserved, and Capacity"),
        (r"\bCPU, Memory, and Disk\b", "On-Hand, Reserved, and Capacity"),
        (r"\bCpu Memory And Disk\b", "On-Hand Reserved And Capacity"),
        (r"\bCpu Memory And Storage\b", "On-Hand Reserved And Capacity"),
        (r"\bCPU Memory And Storage\b", "On-Hand Reserved And Capacity"),
        (r"\bLive Cpu Memory And Storage\b", "Live On-Hand Reserved And Capacity"),
        (r"\bLive CPU Memory And Storage\b", "Live On-Hand Reserved And Capacity"),
        (r"\bCPU \(processor\)\b", "On Hand (available qty ratio)"),
        (r"\bMemory \(working memory\)\b", "Reserved (reserved qty ratio)"),
        (r"\bDisk \(storage space\)\b", "Capacity (warehouse fill ratio)"),
        (r"\bCPU \(processor\)", "On Hand (available qty ratio)"),
        (r"\bMemory = % memory in use\b", "Reserved = % of on-hand qty reserved"),
        (r"\bStorage = % storage in use\b", "Capacity = % of warehouse capacity used"),
        (r"\bCPU = % processing capacity in use\b", "On Hand = % of expected stock available"),
        (r"\bCPU per core \(core0–core3\)\b", "per-bin stock availability (bin0–bin3)"),
        (r"\bCPU exceeds 85%\b", "On-Hand pressure exceeds 85%"),
        (r"\bCPU and memory\b", "On-Hand and Reserved utilization"),
        (r"\bCPU and Memory\b", "On-Hand and Reserved utilization"),
        (r"\bCpu And Memory\b", "On-Hand And Reserved utilization"),
        (r"\bCPU/memory\b", "On-Hand/Reserved"),
        # Network → warehouse transfer semantics
        (r"\bNetwork - All Service connections\b", "Integration - All Warehouse Transfer Links"),
        (r"\bNetwork - Service connection Details\b", "Integration - Warehouse Transfer Link Details"),
        (r"\bNetwork - All Transfer Routes\b", "Integration - All Transfer Routes"),
        (r"\bNetwork - Transfer Routing Details\b", "Integration - Transfer Routing Details"),
        (r"\bNetwork - Service connection Traffic\b", "Integration - Transfer Link Throughput"),
        (r"\bNetwork - Service connection State\b", "Integration - Transfer Link State"),
        (r"\bService connection Management\b", "Warehouse Transfer Link Management"),
        (r"\bService connection Details\b", "Warehouse Transfer Link Details"),
        (r"\bCreate Service connection\b", "Create Warehouse Transfer Link"),
        (r"\bEdit Service connection\b", "Edit Warehouse Transfer Link"),
        (r"\bDelete Service connection\b", "Delete Warehouse Transfer Link"),
        (r"\bService connections\b", "Warehouse transfer links"),
        (r"\bService connection\b", "Warehouse transfer link"),
        (r"\btunnel_id\b", "transfer_link_id"),
        (r"\btunnel_name\b", "transfer_link_name"),
        (r"\btunnel_state\b", "transfer_link_state"),
        (r"\bagreed network scope\b", "agreed warehouse scope"),
        (r"\bdevelopment network\b", "development environment"),
        (r"\bnetwork requirements\b", "platform connectivity requirements"),
        (r"\bnetwork team\b", "platform/infrastructure team"),
        (r"\bPolicy Group\b", "Stock Transfer Rule"),
        (r"\bpolicy group\b", "stock transfer rule"),
        (r"\bTransfer Policy Groups?\b", "Stock Transfer Rules"),
        (r"\bvirtual routing instances\b", "stock transfer rule definitions"),
        (r"\brouting topology and dynamic routing parameters\b", "warehouse transfer topology and transfer priority parameters"),
        (r"\brouting topology\b", "warehouse transfer topology"),
        (r"\bdynamic routing parameters\b", "transfer priority parameters"),
        (r"\bCIDR string\b", "destination warehouse path string"),
        (r"\bCIDR\b", "destination warehouse scope"),
        (r"\blearned prefix count\b", "learned destination warehouse count"),
        (r"\bscopes_received\b", "destinations_received"),
        (r"\bScopes Received\b", "Destinations Received"),
        (r"\bpartner exchange protocol used to share destination scopes between stock item\b", "partner exchange used to share destination warehouses between stock items"),
        (r"\bsearch_device_name\b", "search_item_name"),
        (r"\bZZ-DEVICE-720\b", "ZZ-ITEM-720"),
        (r"\bnot device configuration deployment\b", "not item activation jobs"),
        (r"\boverloaded resources\b", "stock pressure and capacity risk"),
        (r"\bdetect overloaded resources\b", "detect stock pressure and capacity risk"),
        (r"\bresource pressure\b", "stock pressure"),
        (r"\bOverall Health\b", "Overall Stock Health"),
        (r"\boverall health\b", "overall stock health"),
        (r"\bUnable to calculate health\b", "Unable to calculate stock health"),
        (r"\bGood Health Badge\b", "Good Stock Health Badge"),
        (r"\bGood Overall Health\b", "Good Overall Stock Health"),
        (r"\bhealth dash\b", "stock health dash"),
        (r"\bUp Service connections\b", "Up warehouse transfer links"),
        (r"\bUp warehouse transfer links\b", "Up warehouse transfer links"),
        (r"\bUp fulfillment lines\b", "Active fulfillment lines"),
        (r"\bWarehouse link Up/Down State\b", "Warehouse Transfer Link Up/Down State"),
        (r"\bStock Item-X, Gemtek, Lanner\b", "Stock Item-X, Carton SKU, Pallet SKU"),
        (r"\bGemtek, Lanner\b", "Carton SKU, Pallet SKU"),
        (r"\bEQ-DXB-00412\b", "SKU-DXB-00412"),
        (r"\bMonitor All Warehouses Health and Connectivity\b", "Monitor All Warehouses Stock Health"),
        (r"\bstock health and Connectivity\b", "stock health"),
        (r"\bVM network connectivity\b", "VM host connectivity"),
        (r"\b\* Routing\*\b", "* Host routing"),
    ]
    for pat, repl in replacements:
        out = re.sub(pat, repl, out)

    # Lone leftover CPU/Memory/Disk as resource metrics (not already rewritten phrases)
    out = re.sub(r"\bCPU\b", "On-Hand", out)
    out = re.sub(r"\bCpu\b", "On-Hand", out)
    out = re.sub(r"\bMemory\b(?! Utilization)", "Reserved", out)
    out = re.sub(
        r"\bDisk\b(?! space)(?! \(storage)",
        "Capacity",
        out,
    )
    out = re.sub(r"\bfirmware\b", "item revision", out, flags=re.I)
    return out


def apply_ticket_specific(ticket: dict) -> None:
    tid = ticket["source_id"]
    title = ticket.get("title") or ""

    # Empty epic title-only domain fixes (preserve empty content/description)
    epic_titles = {
        "SHN-155": "SHOPNOVA: Item Master Management",
        "SHN-158": "SHOPNOVA: Warehouse & Fulfillment Workflows",
        "SHN-340": "ShopNova: Sales & Fulfillment Analytics",
    }
    if tid in epic_titles:
        ticket["title"] = epic_titles[tid]
        return

    # Differentiate 870 vs 871 titles (baseline titles were identical)
    if tid == "SHN-870":
        ticket["title"] = "Identify ShopNova development platform connectivity requirements"
    elif tid == "SHN-871":
        ticket["title"] = "Document ShopNova development platform connectivity scope"

    # SHN-185: native SRE monitoring narrative without Active/Expired interchangeability
    if tid == "SHN-185":
        ticket["title"] = "Stock Reservation Entry Monitoring List"
        content = (
            "As an Admin or Inventory Viewer, I want to view a list of Stock Reservation Entries "
            "with their status and quantity information so that I can monitor reserved inventory.\n\n"
            "Notes:\n"
            "- Status filter options use native ERPNext Stock Reservation Entry statuses. "
            "Default monitoring focus: All, Reserved, Delivered. Additional native statuses "
            "(Draft, Partially Reserved, Partially Delivered, Partially Used, Cancelled, Closed) "
            "may appear in the list or advanced filters.\n"
            "- Reserved = stock currently set aside against a voucher (Sales Order / Work Order / etc.).\n"
            "- Delivered = reserved quantity has been fully delivered against the voucher "
            "(successful fulfillment). Delivered is a fulfillment completion state.\n"
            "- Cancelled = intentional unreservation (Cancel / Unreserve). Cancelled is not Delivered "
            "and must not be used as a stand-in for completed fulfillment or for expired holds.\n"
            "- Native ERPNext Stock Reservation Entry has no Active or Expired status. "
            "Do not invent those statuses in filters, counters, or tests.\n"
            "- Read-only: reservations cannot be created or edited from this monitoring list.\n"
            "- Columns include reservation identity, item, warehouse, voucher, reserved qty, "
            "delivered qty, and status.\n"
        )
        ticket["content"] = content
        if ticket.get("description") is not None:
            ticket["description"] = content
        return

    # SHN-512 already correct; reinforce Cancelled ≠ Delivered
    if tid == "SHN-512":
        note = (
            "\n\nNotes:\n"
            "- Delivered means reserved qty was fully delivered (fulfillment completed). "
            "It is not Cancelled (unreserve) and not an expiration event.\n"
        )
        c = ticket.get("content") or ""
        if "Notes:" not in c:
            ticket["content"] = c.rstrip() + note
            if ticket.get("description") == c or ticket.get("description"):
                ticket["description"] = ticket["content"]
        return

    # Title-level fixes for resource/network tickets before scrub
    title_map = {
        "SHN-561": "View Stock Utilization",
        "SHN-747": "View Stock Item Stock Utilization",
        "SHN-889": "Operations - Stock Item Utilization from Stock Availability API",
        "SHN-954": "get value of stock item On-Hand and Reserved utilization from Stock Availability API",
        "SHN-1052": 'Overall Stock Health shows "—" instead of matching Stock Availability API On-Hand and Reserved',
        "SHN-1051": "Admin Sees Overall Stock Health Matching Stock Availability API On-Hand And Reserved On Stock Item Status Card",
        "SHN-965": "Admin Sees Good Overall Stock Health On Stock Item Status Card When On-Hand Reserved And Capacity Are Below Thresholds",
        "SHN-922": "Admin Sees Good Stock Health Badge When On-Hand Reserved And Capacity Are Below Seventy Percent",
        "SHN-938": "Item details header stock health dash missing Unable to calculate stock health tooltip",
        "SHN-717": "Active stock item Stock Utilization tab does not show Warehouse Capacity Utilization chart when Stock Availability data is present",
        "SHN-678": "Admin Sees Live On-Hand Reserved And Capacity From Stock Availability Dashboard On Failed Stock Item Stock Utilization Tab",
        "SHN-670": "Admin Sees Live On-Hand Reserved And Capacity From Stock Availability Dashboard On Active Stock Item Stock Utilization Tab",
        "SHN-692": "Admin Sees No Stock Availability Dashboard Data Available On Unlinked Stock Item Stock Utilization Tab",
        "SHN-686": "Admin Sees No Stock Availability Dashboard Data Available On Unlinked Stock Item Stock Utilization Tab",
        "SHN-648": "View Stock Item Details — Imported State",
        "SHN-554": "Stock Item Details — Saved State",
        "SHN-555": "View Stock Item Details — Activating and Deactivating State",
        "SHN-556": "View Stock Item Details — Active State",
        "SHN-557": "View Stock Item Details — Failed State",
        "SHN-558": "View Stock Item Details — Unlinked State",
        "SHN-576": "Activation Timeout — Auto Fail",
        "SHN-568": "Retry Activation - Failed Configuration",
        "SHN-567": "Edit Stock Item Configuration - Failed Activation",
        "SHN-565": "Activate Stock Item Configuration",
        "SHN-564": "Configure Stock Transfer — Step 3: Review and Activate",
        "SHN-1080": "Save & Activate reports Activation but item details do not show Activation status",
        "SHN-945": "Integration - All Warehouse Transfer Links",
        "SHN-946": "Integration - Warehouse Transfer Link Details",
        "SHN-947": "Integration - All Transfer Routes",
        "SHN-948": "Integration - Transfer Routing Details",
        "SHN-892": "Integration - Transfer Link Throughput and Identification Data from Stock Availability API",
        "SHN-891": "Integration - Transfer Link State and Count from Stock Availability API",
        "SHN-887": "Operations - Warehouse Transfer Link Up/Down State from Stock Availability API",
        "SHN-893": "Operations - Transfer Routing, Partner Table, and Stock Transfer Rule Data from Stock Availability Dashboard",
        "SHN-1024": "Dashboard - active total warehouse transfer links - replace mock data with Stock Availability API data",
        "SHN-1047": "Admin Sees Live Up Warehouse Transfer Links From Stock Availability API On Stock Item Status Card",
        "SHN-1050": "Admin Sees Last inventory sync Matching Stock Availability API Uptime Calculation On Stock Item Status Card",
        "SHN-931": "Admin Sees Actual Inventory Status When Stock Item Is Configuring Or Activating",
        "SHN-658": "Admin Sees Item Attributes And Configuration Information On Activating Stock Item Overview Tab",
        "SHN-656": "Admin Sees No Header Actions On Activating Stock Item Details",
        "SHN-654": "Admin Sees Info Banner With Spinner That Stock Item Is Activating And Awaiting Background Job",
        "SHN-660": "Admin Sees Data Not Available Message On Activating Order Fulfillment Lines Warehouse Transfer Links",
        "SHN-661": "Admin Sees Data Not Available Message On Deactivating Order Fulfillment Lines Warehouse Transfer Links",
        "SHN-720": "Monitor All Warehouses Stock Health",
        "SHN-703": "Configure stock item Stock Transfer Rule validation",
        "SHN-792": "Admin Search Does Not Match Stock Item Names",
        "SHN-638": "Admin Views Comprehensive Stock Item Information on Details Page",
        "SHN-958": "Active fulfillment lines",
        "SHN-1023": "Up warehouse transfer links",
    }
    if tid in title_map:
        ticket["title"] = title_map[tid]

    for field in text_fields(ticket):
        if field == "title" and tid in title_map:
            continue
        val = ticket.get(field)
        if isinstance(val, str) and val:
            ticket[field] = scrub_text(val)

    # Keep title scrubbed if not in explicit map
    if tid not in title_map and isinstance(ticket.get("title"), str):
        ticket["title"] = scrub_text(ticket["title"])


def relationship_fingerprint(tickets: list[dict]) -> str:
    edges = []
    for t in tickets:
        sid = t["source_id"]
        for rel in t.get("relationships") or []:
            edges.append((sid, rel.get("type"), rel.get("target_id")))
    edges.sort()
    raw = json.dumps(edges, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def empty_ids(tickets: list[dict]) -> list[str]:
    out = []
    for t in tickets:
        if not (t.get("content") or "").strip() and not (t.get("description") or "").strip():
            out.append(t["source_id"])
    return sorted(out)


def residue_hits(tickets: list[dict]) -> dict[str, list[str]]:
    patterns = {
        "CPU": re.compile(r"\bCPU\b"),
        "Monitoring Service": re.compile(r"Monitoring Service", re.I),
        "System Resources": re.compile(r"System Resources", re.I),
        "Topology": re.compile(r"\bTopology\b"),
        "App Awareness": re.compile(r"App Awareness", re.I),
        "firmware": re.compile(r"\bfirmware\b", re.I),
        "tunnel_": re.compile(r"\btunnel_", re.I),
        "Policy Group": re.compile(r"Policy Group", re.I),
        "device": re.compile(r"\bdevice\b", re.I),
        "Expired SRE": re.compile(r"\bExpired\b"),
        "Active SRE status": re.compile(r"status filter Active|\bActive\b reservation status", re.I),
    }
    hits: dict[str, list[str]] = {k: [] for k in patterns}
    for t in tickets:
        blob = "\n".join(
            [
                t.get("title") or "",
                t.get("content") or "",
                t.get("description") or "",
            ]
        )
        for name, pat in patterns.items():
            if name == "Expired SRE":
                # invite expiry is OK; flag only near reservation language
                if re.search(r"Stock Reservation|reservation status", blob, re.I) and pat.search(blob):
                    if re.search(r"no Active or Expired|not.*Expired", blob, re.I):
                        continue
                    hits[name].append(t["source_id"])
            elif pat.search(blob):
                hits[name].append(t["source_id"])
    return {k: v for k, v in hits.items() if v}


def main() -> None:
    tickets = json.loads(CORPUS.read_text())
    baseline = json.loads(BASELINE.read_text())
    before = copy.deepcopy(tickets)

    before_fp = relationship_fingerprint(before)
    before_types = Counter(t["source_type"] for t in before)
    before_empty = empty_ids(before)
    before_ids = sorted(t["source_id"] for t in before)

    for t in tickets:
        apply_ticket_specific(t)

    after_fp = relationship_fingerprint(tickets)
    after_types = Counter(t["source_type"] for t in tickets)
    after_empty = empty_ids(tickets)
    after_ids = sorted(t["source_id"] for t in tickets)

    assert after_ids == before_ids == sorted(t["source_id"] for t in baseline)
    assert len(after_ids) == 589
    assert after_fp == before_fp, "relationship fingerprint changed"
    assert after_types == before_types
    assert after_empty == before_empty, (
        f"empty set drifted: removed={set(before_empty)-set(after_empty)} "
        f"added={set(after_empty)-set(before_empty)}"
    )
    type_mismatch = [
        t["source_id"]
        for t in tickets
        if t["source_type"] != next(b["source_type"] for b in baseline if b["source_id"] == t["source_id"])
    ]
    assert not type_mismatch

    # Sync description when it previously mirrored content
    before_by = {t["source_id"]: t for t in before}
    for t in tickets:
        b = before_by[t["source_id"]]
        if (b.get("content") or "") == (b.get("description") or ""):
            t["description"] = t.get("content")

    CORPUS.write_text(json.dumps(tickets, ensure_ascii=False, indent=2) + "\n")
    sha = hashlib.sha256(CORPUS.read_bytes()).hexdigest()
    residues = residue_hits(tickets)

    report = {
        "corpus_sha256": sha,
        "ticket_count": 589,
        "source_type_field": "source_type",
        "type_counts": dict(after_types),
        "relationship_fingerprint_sha256": after_fp,
        "empty_definition": "content and description both empty/whitespace",
        "empty_count": len(after_empty),
        "empty_ids": after_empty,
        "empty_epics_verified": {
            "SHN-155": before_by["SHN-155"].get("title"),
            "SHN-157": before_by["SHN-157"].get("title"),
            "SHN-158": before_by["SHN-158"].get("title"),
            "SHN-340": before_by["SHN-340"].get("title"),
        },
        "empty_epics_titles_after": {
            tid: next(t["title"] for t in tickets if t["source_id"] == tid)
            for tid in ["SHN-155", "SHN-157", "SHN-158", "SHN-340"]
        },
        "baseline_empty_match": after_empty == empty_ids(baseline),
        "residue_hits_after": residues,
        "sre_lifecycle_decision": {
            "native_statuses": [
                "Draft",
                "Partially Reserved",
                "Reserved",
                "Partially Delivered",
                "Partially Used",
                "Delivered",
                "Cancelled",
                "Closed",
            ],
            "not_native": ["Active", "Expired"],
            "Delivered": "fulfillment completed (reserved qty fully delivered)",
            "Cancelled": "intentional unreserve — not interchangeable with Delivered",
            "cluster": [
                "SHN-185",
                "SHN-187",
                "SHN-188",
                "SHN-351",
                "SHN-362",
                "SHN-502",
                "SHN-510",
                "SHN-511",
                "SHN-512",
                "SHN-533",
                "SHN-583",
            ],
        },
        "platform_tickets": {
            "SHN-869": next(t["title"] for t in tickets if t["source_id"] == "SHN-869"),
            "SHN-870": next(t["title"] for t in tickets if t["source_id"] == "SHN-870"),
            "SHN-871": next(t["title"] for t in tickets if t["source_id"] == "SHN-871"),
        },
    }
    print(json.dumps(report, indent=2))
    (SPIKE / "tools" / "step1_last_run.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
