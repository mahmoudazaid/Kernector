#!/usr/bin/env python3
"""Seed two workspaces with users, projects, and embedded GitHub-shaped docs.

Creates:
  - admin (system_admin + workspace_admin on both workspaces)
  - member (member on both workspaces)
  - ws_alpha / ws_beta each with one project, repo association, and READY docs

Run from the 497 worktree root:
  uv run python data/seed/seed_cross_workspace_demo.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env", override=False)

from application.contracts import IngestRequest
from application.project.associations import AssociateSourceRequest
from application.project.projects import CreateProjectRequest
from composition.auth import build_auth_store, clear_auth_store_cache, create_local_user
from composition.auth.system_admin import bootstrap_or_grant_system_admin
from composition.container import (
    build_document_catalog,
    build_ingest_knowledge,
    build_processing_profile,
    build_vector_store,
    load_runtime_settings,
)
from composition.project.container import build_project_use_cases
from composition.providers.runtime import build_workspace_ai_runtime
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
    fingerprint_text,
)
from domain.project.models import SourceScope

ADMIN_USER = "admin"
ADMIN_PASS = "admin-pass-497"
MEMBER_USER = "member"
MEMBER_PASS = "member-pass-497"

WORKSPACES = (
    {
        "id": "ws_alpha",
        "project_name": "Alpha Orders",
        "project_slug": "alpha-orders",
        "repo": "acme/alpha-orders",
        "docs": (
            {
                "path": "services/orders/handler.py",
                "title": "Alpha order handler",
                "content": (
                    "Alpha Orders workspace: checkout places orders through the "
                    "OrdersService. Refunds call cancel_order and emit ORDER_REFUNDED. "
                    "Unique marker: ALPHA_CHECKOUT_PIPELINE."
                ),
            },
            {
                "path": "docs/runbook.md",
                "title": "Alpha runbook",
                "content": (
                    "Alpha ops runbook for scaling the checkout queue. "
                    "Pager duty covers ALPHA_CHECKOUT_PIPELINE incidents only."
                ),
            },
        ),
    },
    {
        "id": "ws_beta",
        "project_name": "Beta Inventory",
        "project_slug": "beta-inventory",
        "repo": "acme/beta-inventory",
        "docs": (
            {
                "path": "services/stock/ledger.py",
                "title": "Beta stock ledger",
                "content": (
                    "Beta Inventory workspace: stock adjustments update the ledger "
                    "via StockLedger.reserve. Low stock raises STOCK_LOW alerts. "
                    "Unique marker: BETA_STOCK_LEDGER."
                ),
            },
            {
                "path": "docs/inventory.md",
                "title": "Beta inventory notes",
                "content": (
                    "Beta warehouse notes for cycle counts. Reconcile against "
                    "BETA_STOCK_LEDGER before publishing availability."
                ),
            },
        ),
    },
)


def _ensure_user(username: str, password: str):
    store = build_auth_store()
    existing = store.get_user_by_username(username)
    if existing is not None:
        print(f"user exists: {username} ({existing.user_id})")
        return existing
    user = create_local_user(username, password)
    print(f"created user: {username} ({user.user_id})")
    return user


def _seed_workspace(settings, *, workspace: dict, admin_id: str, member_id: str) -> None:
    ws = workspace["id"]
    print(f"\n=== workspace {ws} ===")
    projects = build_project_use_cases(settings, workspace_id=ws)
    created = projects.create.execute(
        CreateProjectRequest(name=workspace["project_name"], slug=workspace["project_slug"])
    )
    print(f"project: {created.project_id} ({created.slug})")

    scope = SourceScope("gh-1", "repo", workspace["repo"])
    association = projects.associate.execute(
        AssociateSourceRequest(
            project_id=created.project_id,
            scope=scope,
            roles=("backend",),
            created_by=ADMIN_USER,
        )
    )
    print(f"associated {scope.scope_value} state={association.state.value}")

    store = build_auth_store(settings)
    store.grant_membership_with_projects(
        admin_id, ws, (created.project_id,), role="workspace_admin"
    )
    store.grant_membership_with_projects(
        member_id, ws, (created.project_id,), role="member"
    )
    print("granted admin=workspace_admin member=member + project access")

    ai_runtime = build_workspace_ai_runtime(settings, workspace_id=ws)
    profile = build_processing_profile(
        settings, workspace_id=ws, ai_runtime=ai_runtime
    )
    vector_store = build_vector_store(settings, workspace_id=ws)
    ingest = build_ingest_knowledge(
        settings,
        vector_store=vector_store,
        workspace_id=ws,
        ai_runtime=ai_runtime,
    )
    catalog = build_document_catalog(settings, workspace_id=ws)
    now = datetime.now(UTC)

    documents: list[SourceDocument] = []
    for doc in workspace["docs"]:
        source_id = f"{workspace['repo']}:{doc['path']}"
        reference = SourceReference(source_id, SourceType.GITHUB)
        documents.append(
            SourceDocument(
                SourceMetadata(
                    reference=reference,
                    title=doc["title"],
                    provider="github",
                    content_format="text/plain",
                    created_at=now,
                    updated_at=now,
                    extra={"path": doc["path"], "repository": workspace["repo"]},
                ),
                doc["content"],
            )
        )

    response = ingest.execute(IngestRequest(documents=documents))
    print(
        f"ingest: embedded={response.chunks_embedded} "
        f"reused={response.chunks_reused}"
    )

    for source_doc in documents:
        catalog.upsert(
            CatalogDocument(
                reference=source_doc.reference,
                file_name=source_doc.metadata.extra.get("path", "doc.txt"),
                title=source_doc.metadata.title,
                content_format=source_doc.metadata.content_format,
                status=CatalogStatus.READY,
                created_at=now,
                updated_at=now,
                chunk_count=1,
                error=None,
                revision="seed-1",
                connector_id="gh-1",
                content_fingerprint=fingerprint_text(source_doc.content),
                processing_fingerprint=profile.fingerprint,
            )
        )
        print(f"catalog READY: {source_doc.source_id}")


def main() -> int:
    clear_auth_store_cache()
    settings = load_runtime_settings()
    print(f"root={ROOT}")
    print(f"auth={settings.auth.sql_path}")
    print(f"catalog={settings.document_catalog.sql_path}")
    print(f"chroma={settings.chroma.persist_path}")

    admin = _ensure_user(ADMIN_USER, ADMIN_PASS)
    member = _ensure_user(MEMBER_USER, MEMBER_PASS)
    role = bootstrap_or_grant_system_admin(
        ADMIN_USER, actor_username=None, settings=settings
    )
    print(f"system_admin: {ADMIN_USER} status={role.status}")

    for workspace in WORKSPACES:
        _seed_workspace(
            settings,
            workspace=workspace,
            admin_id=admin.user_id,
            member_id=member.user_id,
        )

    print("\nSeed complete.")
    print(f"  admin / {ADMIN_PASS}")
    print(f"  member / {MEMBER_PASS}")
    print("  workspaces: ws_alpha, ws_beta")
    print("  Chat Scope → All accessible workspaces to fan out retrieval.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
