#!/usr/bin/env python3
"""Config A exploratory benchmark — real AssembleProjectContext + AskKnowledge.

Spike-local (#734). Indexes anonymized ShopNova via Kernector ingest/embed,
seeds System AI Settings from OpenRouter credentials, and runs Config A cases
without fabricating ground truth or acceptance metrics.

Acceptance gates stay closed. Results are tagged exploratory only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import traceback
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
for _path in (str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.citation_validation import (  # noqa: E402
    CitationContext,
    EvidenceIndexEntry,
)
from contracts.outcomes import classify_case_outcome, summarize_outcomes  # noqa: E402
from contracts.source_identity import (  # noqa: E402
    JiraCatalogIdentityMap,
    impact_kinds_for_source_type,
)
from contracts.dataset import load_shopnova_v1  # noqa: E402
from contracts.evaluation_modes import (  # noqa: E402
    EvaluationMode,
    assert_modes_not_mixed,
    evaluate_acceptance_readiness,
    evaluate_exploratory_readiness,
    tag_result,
)
from poc.eval_context import EvalRunContext  # noqa: E402
from poc.prompts import (  # noqa: E402
    IMPACT_PROMPT_KEY,
    Spike734PromptRepository,
    impact_prompt_content_hash,
)
from poc.runner import ConfigARunnerError, run_config_a_case  # noqa: E402

CONNECTOR_ID = "shopnova-eval"
INSTANCE_ID = "shopnova-eval"
PROJECT_KEY = "SHN"
WORKSPACE_ID = "spike734-config-a"
ACTOR_USERNAME = "spike734-eval"
DEFAULT_SMOKE_IDS = ("SHN-187", "SHN-533", "SHN-337", "SHN-738", "SHN-508")

_SOURCE_TYPE_TO_JIRA = {
    "user_story": "Story",
    "bug": "Bug",
    "test": "Test",
    "technical_story": "Story",
    "task": "Task",
    "epic": "Epic",
    "sub_task": "Sub-task",
}


def _git_sha() -> str:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=REPO, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _working_tree_dirty() -> bool:
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO, stderr=subprocess.DEVNULL
        )
        return bool(out.strip())
    except (OSError, subprocess.CalledProcessError):
        return True


def _parse_commented_env(env_path: Path) -> dict[str, str]:
    """Load KEY=VALUE from active and ``# KEY=`` commented lines (no secrets logged)."""
    found: dict[str, str] = {}
    if not env_path.is_file():
        return found
    pattern = re.compile(r"^\s*#?\s*([A-Z0-9_]+)=(.*)$")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if not match:
            continue
        key, raw = match.group(1), match.group(2).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1]
        if key not in found or not found[key]:
            found[key] = raw
    return found


def _resolve_openrouter() -> dict[str, str]:
    file_vals = _parse_commented_env(REPO / ".env")
    api_key = (os.environ.get("OPENROUTER_API_KEY") or file_vals.get("OPENROUTER_API_KEY") or "").strip()
    chat_model = (
        os.environ.get("OPENROUTER_MODEL")
        or file_vals.get("OPENROUTER_MODEL")
        or "openai/gpt-5-mini"
    ).strip()
    embedding_model = (
        os.environ.get("OPENROUTER_EMBEDDING_MODEL")
        or file_vals.get("OPENROUTER_EMBEDDING_MODEL")
        or "qwen/qwen3-embedding-8b"
    ).strip()
    base_url = (
        os.environ.get("OPENROUTER_BASE_URL")
        or file_vals.get("OPENROUTER_BASE_URL")
        or ""
    ).strip() or None
    if not api_key:
        raise SystemExit(
            "OPENROUTER_API_KEY missing (set env or uncomment in .env). "
            "Required for System AI Settings seed."
        )
    return {
        "api_key": api_key,
        "chat_model": chat_model,
        "embedding_model": embedding_model,
        "base_url": base_url or "",
    }


def _parse_updated_at(raw: object, *, corpus_timezone: str) -> datetime:
    text = str(raw or "").strip()
    if not text:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        # corpus_timezone is documented as UTC for ShopNova v1.
        del corpus_timezone
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _catalog_source_id(issue_key: str) -> str:
    from infrastructure.connectors.jira.issue_documents import project_source_id_prefix

    return f"{project_source_id_prefix(INSTANCE_ID, PROJECT_KEY)}{issue_key}"


def _ticket_content(ticket: dict[str, Any]) -> str:
    content = str(ticket.get("content") or "").strip()
    if content:
        return content
    title = str(ticket.get("title") or ticket.get("source_id") or "untitled").strip()
    return title


def _jira_fields_from_relationships(
    ticket: dict[str, Any],
) -> dict[str, Any]:
    fields: dict[str, Any] = {"issuelinks": [], "subtasks": []}
    for rel in ticket.get("relationships") or []:
        if not isinstance(rel, dict):
            continue
        target = str(rel.get("target_id") or "").strip()
        if not target:
            continue
        rel_type = str(rel.get("type") or "Relates").strip() or "Relates"
        direction = str(rel.get("direction") or "outward").strip().lower()
        if rel_type in {"Epic Link", "Parent"} or (
            rel_type == "parent" and direction == "outward"
        ):
            if direction in {"outward", "out"}:
                fields["parent"] = {"key": target}
            continue
        if rel_type in {"Sub-task", "subtask"} and direction in {"outward", "out"}:
            fields["subtasks"].append({"key": target})
            continue
        link: dict[str, Any] = {
            "type": {
                "name": rel_type,
                "outward": rel_type,
                "inward": rel_type,
            }
        }
        if direction in {"inward", "in"}:
            link["inwardIssue"] = {"key": target}
        else:
            link["outwardIssue"] = {"key": target}
        fields["issuelinks"].append(link)
    return fields


def _build_source_document(ticket: dict[str, Any], *, corpus_timezone: str):
    from domain.knowledge import SourceDocument, SourceMetadata, SourceReference, SourceType
    from infrastructure.connectors.jira.link_extractor import (
        LINKS_FINGERPRINT_EXTRA_KEY,
        PROVIDER_LINKS_EXTRA_KEY,
        build_provider_links_payload,
        encode_provider_links,
        fingerprint_provider_links,
    )

    issue_key = str(ticket["source_id"])
    updated = _parse_updated_at(ticket.get("updated_at"), corpus_timezone=corpus_timezone)
    updated_iso = updated.isoformat().replace("+00:00", "Z")
    source_type = str(ticket.get("source_type") or "task")
    jira_issue_type = _SOURCE_TYPE_TO_JIRA.get(source_type, "Task")
    title = str(ticket.get("title") or issue_key).strip()
    content = _ticket_content(ticket)
    fields = _jira_fields_from_relationships(ticket)
    links_payload = build_provider_links_payload(issue_key=issue_key, fields=fields)
    encoded_links = encode_provider_links(links_payload)
    catalog_id = _catalog_source_id(issue_key)
    metadata = SourceMetadata(
        reference=SourceReference(catalog_id, SourceType.JIRA),
        title=f"{issue_key}: {title}",
        provider="jira",
        content_format="markdown",
        updated_at=updated,
        extra={
            "file_name": f"{issue_key}.md",
            "connector_id": CONNECTOR_ID,
            "jira_issue_key": issue_key,
            "jira_issue_type": jira_issue_type,
            "jira_issue_url": f"https://shopnova-eval.example/browse/{issue_key}",
            "jira_instance_id": INSTANCE_ID,
            "jira_project_key": PROJECT_KEY,
            "jira_site_url": "https://shopnova-eval.example",
            "jira_updated_at": updated_iso,
            PROVIDER_LINKS_EXTRA_KEY: encoded_links,
            LINKS_FINGERPRINT_EXTRA_KEY: fingerprint_provider_links(encoded_links),
        },
    )
    return SourceDocument(metadata, content)


def _select_tickets_for_index(
    corpus: list[dict[str, Any]],
    *,
    case_ids: tuple[str, ...],
    max_docs: int | None,
) -> list[dict[str, Any]]:
    by_id = {str(t["source_id"]): t for t in corpus if t.get("source_id")}
    if max_docs is None or max_docs >= len(corpus):
        return list(corpus)
    needed: set[str] = set(case_ids)
    for case_id in case_ids:
        ticket = by_id.get(case_id)
        if not ticket:
            continue
        for rel in ticket.get("relationships") or []:
            if isinstance(rel, dict) and rel.get("target_id"):
                needed.add(str(rel["target_id"]))
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key in sorted(needed):
        ticket = by_id.get(key)
        if ticket and key not in seen:
            selected.append(ticket)
            seen.add(key)
    for ticket in corpus:
        if len(selected) >= max_docs:
            break
        key = str(ticket["source_id"])
        if key in seen:
            continue
        selected.append(ticket)
        seen.add(key)
    return selected


def _isolate_env(workspace: Path, *, master_key_b64: str, key_version: str) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "chroma").mkdir(exist_ok=True)
    (workspace / "uploads").mkdir(exist_ok=True)
    os.environ["DOCUMENT_CATALOG_SQL_PATH"] = str(workspace / "catalog.sqlite")
    os.environ["DOCUMENT_CATALOG_WORKSPACE_ID"] = WORKSPACE_ID
    os.environ["DOCUMENT_UPLOAD_BLOB_PATH"] = str(workspace / "uploads")
    os.environ["AUTH_SQL_PATH"] = str(workspace / "auth.sqlite")
    os.environ["CHROMA_PERSIST_PATH"] = str(workspace / "chroma")
    os.environ["CHROMA_COLLECTION"] = "spike734_config_a"
    os.environ["DOMAIN_TOOL_PACKS"] = "software-delivery"
    os.environ["WORKSPACE_CREDENTIAL_MASTER_KEY"] = master_key_b64
    os.environ["WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION"] = key_version
    # Disable env AI fallback so System AI Settings are authoritative (#531).
    os.environ.pop("WORKSPACE_AI_ENV_FALLBACK", None)
    os.environ.pop("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", None)


def _seed_system_ai(
    catalog_path: Path,
    *,
    api_key: str,
    chat_model: str,
    embedding_model: str,
    base_url: str,
    master_key: bytes,
) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    crypto = SecretCrypto(
        master_key=master_key,
        key_version=int(
            os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION") or "1"
        ),
    )
    repo = SqlSystemAiProvidersRepository(catalog_path, crypto=crypto)
    repo.upsert_openrouter(
        base_url=base_url or None,
        request_timeout=120,
        api_key=api_key,
        actor_user_id="usr_spike734",
    )
    seed_catalog_models(
        repo,
        "openrouter",
        [
            (chat_model, frozenset({ModelCapability.CHAT})),
            (embedding_model, frozenset({ModelCapability.EMBEDDING})),
        ],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model=chat_model,
        embedding_provider="openrouter",
        embedding_model=embedding_model,
    )


def _provision_project(settings, *, workspace_id: str):
    from application.project.associations import AssociateSource, AssociateSourceRequest
    from application.project.projects import CreateProject, CreateProjectRequest, ListProjects
    from composition.auth import (
        build_auth_store,
        clear_auth_store_cache,
        create_local_user,
        grant_workspace_access,
    )
    from composition.project.container import build_project_store
    from composition.project.vocabulary import build_context_vocabulary
    from domain.auth.principal import Principal
    from domain.project.access import ProjectAccessCaller
    from domain.project.errors import AssociationExistsError, ProjectSlugTakenError
    from domain.project.models import SourceScope
    from application.errors import ConfigurationError
    from infrastructure.connectors.jira.project_scope import PROJECT_KEY_SCOPE_KIND
    from packs.software_delivery.project.contexts import SOFTWARE_DELIVERY_CONTEXTS

    clear_auth_store_cache()
    store = build_project_store(settings, workspace_id=workspace_id)
    try:
        project = CreateProject(store=store).execute(
            CreateProjectRequest(name="ShopNova Config A Eval", slug="shopnova-config-a")
        )
    except ProjectSlugTakenError:
        overviews = ListProjects(store=store).execute()
        matches = [o.project for o in overviews if o.project.slug == "shopnova-config-a"]
        if not matches:
            raise
        project = matches[0]
    vocab = build_context_vocabulary(settings)
    roles = tuple(
        role
        for role in ("business", "testing")
        if role in SOFTWARE_DELIVERY_CONTEXTS
    )
    try:
        AssociateSource(
            store=store,
            vocabulary=vocab,
            connectors=None,
        ).execute(
            AssociateSourceRequest(
                project_id=project.project_id,
                scope=SourceScope(CONNECTOR_ID, PROJECT_KEY_SCOPE_KIND, PROJECT_KEY),
                roles=roles,
                created_by=ACTOR_USERNAME,
            )
        )
    except AssociationExistsError:
        pass
    try:
        create_local_user(ACTOR_USERNAME, "spike734-eval-pass", settings=settings)
    except ConfigurationError:
        # Re-runs against an existing workspace auth DB are fine.
        pass
    grant_workspace_access(
        username=ACTOR_USERNAME,
        project_ids=(project.project_id,),
        role="workspace_admin",
        settings=settings,
        workspace_id=workspace_id,
    )

    user = build_auth_store(settings).get_user_by_username(ACTOR_USERNAME)
    if user is None:
        raise RuntimeError(f"failed to provision local user {ACTOR_USERNAME!r}")
    caller = ProjectAccessCaller(
        principal=Principal(user_id=user.user_id, username=user.username),
        workspace_id=workspace_id,
    )
    return project, caller


def _index_documents(
    settings,
    tickets: list[dict[str, Any]],
    *,
    workspace_id: str,
    corpus_timezone: str,
) -> dict[str, Any]:
    from application.contracts import IngestRequest
    from composition.artifact.container import build_artifact_sync
    from composition.container import (
        build_document_catalog,
        build_ingest_knowledge,
        build_processing_profile,
    )
    from composition.providers.runtime import build_workspace_ai_runtime
    from domain.knowledge import CatalogDocument, CatalogStatus, fingerprint_metadata, fingerprint_text

    ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)
    profile = build_processing_profile(
        settings, workspace_id=workspace_id, ai_runtime=ai_runtime
    )
    ingest = build_ingest_knowledge(
        settings, workspace_id=workspace_id, ai_runtime=ai_runtime
    )
    catalog = build_document_catalog(settings, workspace_id=workspace_id)
    artifact_sync = build_artifact_sync(settings, workspace_id=workspace_id)

    docs = [
        _build_source_document(t, corpus_timezone=corpus_timezone) for t in tickets
    ]
    batch_size = 25
    indexed = 0
    failures: list[dict[str, str]] = []
    now = datetime.now(timezone.utc)
    for start in range(0, len(docs), batch_size):
        batch = docs[start : start + batch_size]
        try:
            response = ingest.execute(IngestRequest(documents=batch))
            indexed += len(batch)
        except Exception as exc:
            for doc in batch:
                failures.append(
                    {
                        "source_id": doc.reference.source_id,
                        "stage": "ingest",
                        "error": str(exc),
                    }
                )
            continue
        for doc in batch:
            try:
                ready = CatalogDocument(
                    reference=doc.reference,
                    file_name=doc.metadata.extra.get("file_name")
                    or f"{doc.metadata.extra.get('jira_issue_key', 'issue')}.md",
                    title=doc.metadata.title,
                    content_format=doc.metadata.content_format,
                    status=CatalogStatus.READY,
                    created_at=now,
                    updated_at=doc.metadata.updated_at or now,
                    chunk_count=0,
                    error=None,
                    revision=doc.metadata.extra.get("jira_updated_at"),
                    connector_id=CONNECTOR_ID,
                    content_fingerprint=fingerprint_text(doc.content),
                    metadata_fingerprint=fingerprint_metadata(doc.metadata),
                    processing_fingerprint=profile.fingerprint,
                )
                # Prefer chunk_count from ingest when available via catalog get.
                existing = catalog.get(doc.reference)
                if existing is not None and existing.chunk_count:
                    ready = CatalogDocument(
                        reference=ready.reference,
                        file_name=ready.file_name,
                        title=ready.title,
                        content_format=ready.content_format,
                        status=ready.status,
                        created_at=existing.created_at,
                        updated_at=ready.updated_at,
                        chunk_count=existing.chunk_count,
                        error=None,
                        revision=ready.revision,
                        connector_id=CONNECTOR_ID,
                        content_fingerprint=ready.content_fingerprint,
                        metadata_fingerprint=ready.metadata_fingerprint,
                        processing_fingerprint=ready.processing_fingerprint,
                    )
                catalog.upsert(ready)
                revision = str(doc.metadata.extra.get("jira_updated_at") or now.isoformat())
                artifact_sync.on_ready(doc, revision=revision)
            except Exception as exc:
                failures.append(
                    {
                        "source_id": doc.reference.source_id,
                        "stage": "catalog_or_artifact_sync",
                        "error": str(exc),
                    }
                )
        del response
    return {
        "indexed_documents": indexed,
        "requested_documents": len(docs),
        "indexed_source_ids": [
            str(t.get("source_id")) for t in tickets if t.get("source_id")
        ],
        "failures": failures,
        "embedding_model": profile.embedding_model,
        "processing_fingerprint": profile.fingerprint,
    }


def _identity_map_for_corpus(
    by_id: dict[str, dict[str, Any]],
) -> JiraCatalogIdentityMap:
    """Build catalog identity map from all known corpus external IDs."""
    return JiraCatalogIdentityMap.build(
        instance_id=INSTANCE_ID,
        project_key=PROJECT_KEY,
        external_ids=tuple(sorted(by_id.keys())),
    )


def _citation_context_for_case(
    *,
    workspace_id: str,
    project_id: str,
    evidence_cutoff_at: str,
    ticket: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    identity: JiraCatalogIdentityMap | None = None,
    indexed_source_ids: frozenset[str] | set[str] | None = None,
) -> CitationContext:
    """Build citation index with catalog-canonical supports_targets/kinds.

    When ``indexed_source_ids`` is provided (preferred), every indexed document
    is available for citation resolution. Semantic support still requires the
    cited artifact's ``supports_targets`` / ``supports_kinds`` to match the claim.
    Without that set, fall back to the case ticket plus one-hop relations.
    """
    identity = identity or _identity_map_for_corpus(by_id)
    issue_key = str(ticket["source_id"])
    if indexed_source_ids is not None:
        keys = set(indexed_source_ids)
        keys.add(issue_key)
    else:
        keys = {issue_key}
        for rel in ticket.get("relationships") or []:
            if isinstance(rel, dict) and rel.get("target_id"):
                keys.add(str(rel["target_id"]))
    index: dict[str, EvidenceIndexEntry] = {}
    authorized: set[str] = set()
    for key in keys:
        peer = by_id.get(key)
        if peer is None:
            continue
        catalog_id = identity.to_catalog(key)
        authorized.add(catalog_id)
        revision = str(
            _parse_updated_at(
                peer.get("updated_at"), corpus_timezone="UTC"
            ).isoformat()
        )
        support_ids = {catalog_id}
        for rel in peer.get("relationships") or []:
            if not isinstance(rel, dict) or not rel.get("target_id"):
                continue
            mapped = identity.try_catalog(str(rel["target_id"]))
            if mapped is not None:
                support_ids.add(mapped)
        source_type = peer.get("source_type")
        index[catalog_id] = EvidenceIndexEntry(
            artifact_id=catalog_id,
            workspace_id=workspace_id,
            project_id=project_id,
            revision_at=revision,
            content=_ticket_content(peer),
            supports_targets=frozenset(support_ids),
            supports_kinds=impact_kinds_for_source_type(
                str(source_type) if source_type is not None else None
            ),
        )
    return CitationContext(
        workspace_id=workspace_id,
        project_id=project_id,
        evidence_cutoff_at=evidence_cutoff_at,
        authorized_artifact_ids=frozenset(authorized),
        index=index,
        identity_resolver=identity.try_catalog,
    )


def _planning_snapshot(ticket: dict[str, Any], *, evidence_cutoff_at: str) -> dict[str, Any]:
    content = _ticket_content(ticket)
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    revision_at = _parse_updated_at(
        ticket.get("updated_at"), corpus_timezone="UTC"
    ).isoformat().replace("+00:00", "Z")
    return {
        "planning_revision_id": f"rev-{ticket['source_id']}-{content_hash[:12]}",
        "content_hash": content_hash,
        "revision_at": revision_at,
        "evidence_cutoff_at": evidence_cutoff_at,
        "source_id": str(ticket["source_id"]),
        "title": str(ticket.get("title") or ""),
        "source_type": str(ticket.get("source_type") or ""),
    }


def _decoding_for_chat_model(chat_model: str) -> dict[str, Any]:
    """Return frozen decoding settings for the exploratory chat model.

    Args:
        chat_model (str): OpenRouter chat model identifier.

    Returns:
        dict[str, Any]: Temperature-only historical pins, plus DeepSeek
        reasoning-disabled inference when that model family is selected.
    """
    decoding: dict[str, Any] = {"temperature": 0.0}
    if "deepseek" in chat_model.lower():
        decoding["reasoning_effort"] = "none"
    return decoding


def install_deepseek_eval_inference(chat_model: str) -> None:
    """Disable DeepSeek reasoning on the eval OpenRouter adapter only.

    DeepSeek v4.1 Flash spends the completion budget on reasoning tokens unless
    OpenRouter receives ``reasoning.effort=none``. Production settings stay
    allowlisted to temperature/max_tokens/top_p. This patch is evaluation-only.

    Args:
        chat_model (str): Resolved OpenRouter chat model identifier.
    """
    if "deepseek" not in chat_model.lower():
        return
    import infrastructure.llm.openrouter as openrouter_mod
    from langchain_openai import ChatOpenAI

    def _deepseek_chat_model(config: Any, settings: Mapping[str, object]) -> Any:
        return ChatOpenAI(
            model=config.model,
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout,
            extra_body={"reasoning": {"effort": "none"}},
            **dict(settings),
        )

    openrouter_mod._default_chat_model = _deepseek_chat_model


def _build_pins(
    *,
    dataset_sha256: str,
    chat_model: str,
) -> dict[str, Any]:
    return {
        "config": "A",
        "adapter_version": "0.1.0",
        "dataset_sha256": dataset_sha256,
        "commit_sha": _git_sha(),
        "working_tree_dirty": _working_tree_dirty(),
        # Must match AskKnowledge RunMeta.model (provider bare model id).
        "model_id": chat_model,
        "model_version": chat_model,
        "prompt_content_hashes": {IMPACT_PROMPT_KEY: impact_prompt_content_hash()},
        "decoding": _decoding_for_chat_model(chat_model),
        "retrieval_limit": 8,
        "assemble_token_budget": 4000,
        "case_set_version": "exploratory-smoke-v1",
        "cluster_key": "shopnova-config-a-exploratory",
        "ci_method": "cluster_bootstrap",
        "gt_freeze_id": None,
        "relationship_summary_limit": 40,
    }


def _serialize_usage(usage: Any) -> dict[str, Any] | None:
    if usage is None:
        return None
    if isinstance(usage, dict):
        return usage
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    # domain.models.Usage is a frozen dataclass (slots); map known fields.
    out: dict[str, Any] = {}
    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "input_tokens",
        "output_tokens",
        "cost",
    ):
        if hasattr(usage, key):
            out[key] = getattr(usage, key)
    return out or None


def _json_safe(value: Any) -> Any:
    """Recursively coerce non-JSON values (e.g. Usage) for result dumps."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump())
    serialized = _serialize_usage(value)
    if serialized is not None and (
        hasattr(value, "prompt_tokens") or hasattr(value, "total_tokens")
    ):
        return serialized
    return str(value)


def _serialize_ask_run(ask_run: dict[str, Any] | None) -> dict[str, Any] | None:
    if not ask_run:
        return None
    return {
        "outcome": ask_run.get("outcome"),
        "model": ask_run.get("model"),
        "latency_ms": ask_run.get("latency_ms"),
        "usage": _serialize_usage(ask_run.get("usage")),
    }


_CODE_FILE_SUFFIXES = (".py", ".js", ".ts", ".tsx", ".jsx", ".json")


def _looks_like_code_file(value: str) -> bool:
    text = str(value or "").replace("\\", "/").strip()
    if not text:
        return False
    return "/" in text or text.endswith(_CODE_FILE_SUFFIXES)


def _retrieved_files_from_run(
    ask_run: dict[str, Any] | None,
    prediction: dict[str, Any] | None,
) -> dict[str, Any]:
    """Persist retrieved citation identifiers and code files for GV8 scoring.

    Config A citations are typically Jira identifiers. Code-file lists stay
    empty unless a retrieved reference is an actual source path. Citation
    validity remains independent of dependency-discovery scoring.

    Args:
        ask_run (dict[str, Any] | None): AskKnowledge run metadata.
        prediction (dict[str, Any] | None): Validated prediction payload.

    Returns:
        dict[str, Any]: Citation identifiers, code files, and counts.
    """
    citations: list[str] = []
    files: list[str] = []

    def _consume(value: Any) -> None:
        text = str(value or "").strip()
        if not text:
            return
        citations.append(text)
        if _looks_like_code_file(text):
            files.append(text.replace("\\", "/"))

    payload = ask_run or {}
    for key in ("citations", "retrieved", "hits", "sources", "documents"):
        raw = payload.get(key)
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    _consume(
                        item.get("source_id")
                        or item.get("reference")
                        or item.get("file")
                        or item.get("source_file")
                    )
                else:
                    _consume(item)
    prediction_payload = prediction or {}
    for impact in prediction_payload.get("impacts") or []:
        if not isinstance(impact, dict):
            continue
        for ref in impact.get("evidence_refs") or []:
            _consume(ref)
    unique_citations = sorted(set(citations))
    unique_files = sorted(set(files))
    return {
        "retrieved_citation_ids": unique_citations,
        "unique_source_files": unique_files,
        "retrieved_code_file_count": len(unique_files),
        "retrieved_citation_count": len(unique_citations),
    }


def run(args: argparse.Namespace) -> int:
    dataset = load_shopnova_v1()
    exploratory_gate = evaluate_exploratory_readiness(
        dataset, owner_authorized_anonymized_corpus=True
    )
    acceptance_gate = evaluate_acceptance_readiness(
        dataset,
        eligible_core=0,
        dual_review_capacity=False,
        planning_snapshots_present=False,
        frozen_gt_count=0,
    )
    if not exploratory_gate.allowed:
        raise SystemExit(
            "exploratory gate blocked: " + "; ".join(exploratory_gate.reasons)
        )

    case_ids = tuple(args.case_ids) if args.case_ids else DEFAULT_SMOKE_IDS
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    missing = [c for c in case_ids if c not in by_id]
    if missing:
        raise SystemExit(f"case ids not in corpus: {missing}")

    openrouter = _resolve_openrouter()
    install_deepseek_eval_inference(openrouter["chat_model"])
    master_key_b64 = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or _parse_commented_env(REPO / ".env").get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or ""
    ).strip()
    key_version = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION")
        or _parse_commented_env(REPO / ".env").get(
            "WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION"
        )
        or "1"
    ).strip()
    if not master_key_b64:
        raise SystemExit("WORKSPACE_CREDENTIAL_MASTER_KEY required")

    import base64

    master_key = base64.b64decode(master_key_b64, validate=True)
    if len(master_key) != 32:
        raise SystemExit("WORKSPACE_CREDENTIAL_MASTER_KEY must decode to 32 bytes")

    workspace = Path(args.workspace_dir).expanduser().resolve()
    _isolate_env(workspace, master_key_b64=master_key_b64, key_version=key_version)

    from infrastructure.config import load_settings

    settings = load_settings()
    catalog_path = Path(os.environ["DOCUMENT_CATALOG_SQL_PATH"])
    _seed_system_ai(
        catalog_path,
        api_key=openrouter["api_key"],
        chat_model=openrouter["chat_model"],
        embedding_model=openrouter["embedding_model"],
        base_url=openrouter["base_url"],
        master_key=master_key,
    )
    # Reload so System AI defaults are visible to composition.
    settings = load_settings()

    project, caller = _provision_project(settings, workspace_id=WORKSPACE_ID)
    tickets = _select_tickets_for_index(
        dataset.corpus, case_ids=case_ids, max_docs=args.max_docs
    )
    skip_index = bool(getattr(args, "skip_index", False))
    catalog_ready = (workspace / "catalog.sqlite").is_file()
    chroma_ready = (workspace / "chroma").is_dir()
    if skip_index and not (catalog_ready and chroma_ready):
        raise SystemExit("skip-index requires an existing catalog and chroma workspace")
    print(
        json.dumps(
            {
                "phase": "index_start" if not skip_index else "index_skip",
                "workspace": str(workspace),
                "documents": len(tickets),
                "cases": list(case_ids),
                "chat_model": openrouter["chat_model"],
                "embedding_model": openrouter["embedding_model"],
                "skip_index": skip_index,
            }
        ),
        flush=True,
    )
    if skip_index:
        index_meta = {
            "indexed": 0,
            "skipped": True,
            "failures": [],
        }
    else:
        index_meta = _index_documents(
            settings,
            tickets,
            workspace_id=WORKSPACE_ID,
            corpus_timezone=str(dataset.meta.get("corpus_timezone") or "UTC"),
        )
    print(
        json.dumps({"phase": "index_done", **{k: v for k, v in index_meta.items() if k != "failures"}, "failure_count": len(index_meta["failures"])}),
        flush=True,
    )

    from application.contracts import AskRequest
    from application.project.assemble_context import AssembleProjectContextRequest
    from composition.container import build_ask_knowledge
    from composition.project.assemble import build_assemble_project_context
    from composition.relationship.container import build_list_artifact_relationships

    assemble = build_assemble_project_context(settings, workspace_id=WORKSPACE_ID)
    list_rels = build_list_artifact_relationships(settings, workspace_id=WORKSPACE_ID)
    ask = build_ask_knowledge(
        settings,
        prompt_repository=Spike734PromptRepository(),
        workspace_id=WORKSPACE_ID,
    )
    pins = _build_pins(
        dataset_sha256=dataset.corpus_sha256,
        chat_model=openrouter["chat_model"],
    )

    identity = _identity_map_for_corpus(by_id)
    indexed_source_ids = frozenset(
        str(t["source_id"]) for t in tickets if t.get("source_id")
    )
    case_results: list[dict[str, Any]] = []
    for case_id in case_ids:
        ticket = by_id[case_id]
        # Cutoff = now so related artifacts with later revision_at remain
        # temporally valid; planning revision_at stays ticket.updated_at (≤ cutoff).
        evidence_cutoff_at = (
            datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        )
        snapshot = _planning_snapshot(ticket, evidence_cutoff_at=evidence_cutoff_at)
        citation_ctx = _citation_context_for_case(
            workspace_id=WORKSPACE_ID,
            project_id=project.project_id,
            evidence_cutoff_at=evidence_cutoff_at,
            ticket=ticket,
            by_id=by_id,
            identity=identity,
            indexed_source_ids=indexed_source_ids,
        )
        ctx = EvalRunContext(
            workspace_id=WORKSPACE_ID,
            project_id=project.project_id,
            caller=caller,
            evidence_cutoff_at=evidence_cutoff_at,
            case_id=case_id,
            source_id=case_id,
            query=f"Planning-time change impact for {case_id}",
            pins=pins,
            index_root=str(workspace),
            shopnova_eval_authorized=True,
        )

        def _assemble(req: AssembleProjectContextRequest, _a=assemble):
            return _a.execute(req)

        def _list_relationships(project_id: str, key: str, filters=None, _l=list_rels):
            try:
                return _l.execute(project_id, key, filters=filters)
            except Exception:
                # Runner treats non-sequences poorly; empty means no graph edges.
                return ()

        record: dict[str, Any] = {
            "case_id": case_id,
            "source_type": ticket.get("source_type"),
            "title": ticket.get("title"),
            "catalog_source_id": _catalog_source_id(case_id),
            "relationship_count": len(ticket.get("relationships") or []),
        }
        try:
            result = run_config_a_case(
                ctx,
                planning_snapshot=snapshot,
                assemble_fn=_assemble,
                list_relationships_fn=_list_relationships,
                ask=ask,
                ask_request_factory=AskRequest,
                citation_context=citation_ctx,
                shopnova_content=True,
            )
            prediction = result.prediction
            impacts = prediction.get("impacts") or []
            missing_evidence = [
                i
                for i in impacts
                if isinstance(i, dict)
                and (
                    not isinstance(i.get("evidence_refs"), list)
                    or not i.get("evidence_refs")
                )
            ]
            ask_meta = _serialize_ask_run(result.ask_run)
            retrieved = _retrieved_files_from_run(result.ask_run, prediction)
            record.update(
                {
                    "status": "ok",
                    "citations_valid": result.citations_valid,
                    "citation_error": result.citation_error,
                    "claim_citation_valid": result.claim_citation_valid,
                    "claim_citation_total": result.claim_citation_total,
                    "relationships_omitted": result.relationships_omitted,
                    "query_truncated": result.query_truncated,
                    "prediction": prediction,
                    "impact_count": len(impacts),
                    "abstained_dimensions": prediction.get("abstained_dimensions"),
                    "unsupported_dimensions": prediction.get("unsupported_dimensions"),
                    "product_gaps": prediction.get("product_gaps"),
                    "missing_evidence_impacts": missing_evidence,
                    "ask_run": ask_meta,
                    "latency_ms": (ask_meta or {}).get("latency_ms"),
                    "token_usage": (ask_meta or {}).get("usage"),
                    "model": (ask_meta or {}).get("model"),
                    "retrieved_citation_ids": retrieved["retrieved_citation_ids"],
                    "unique_source_files": retrieved["unique_source_files"],
                    "retrieved_code_file_count": retrieved["retrieved_code_file_count"],
                    "retrieved_citation_count": retrieved["retrieved_citation_count"],
                }
            )
        except ConfigARunnerError as exc:
            record.update(
                {
                    "status": "runner_error",
                    "error": str(exc),
                    "execution_failure": True,
                }
            )
        except Exception as exc:
            record.update(
                {
                    "status": "execution_failure",
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(limit=8),
                    "execution_failure": True,
                }
            )
        record["outcome"] = classify_case_outcome(record)
        case_results.append(record)
        print(
            json.dumps(
                {
                    "phase": "case",
                    "case_id": case_id,
                    "status": record["status"],
                    "impact_count": record.get("impact_count"),
                    "latency_ms": record.get("latency_ms"),
                    "citations_valid": record.get("citations_valid"),
                    "error": record.get("error"),
                }
            ),
            flush=True,
        )

    envelope = tag_result(
        mode=EvaluationMode.EXPLORATORY,
        measured=False,
        metrics={
            # Explicitly null — do not fabricate accuracy.
            "precision": None,
            "recall": None,
            "f1": None,
            "accuracy": None,
        },
    )
    assert_modes_not_mixed(envelope, None)
    payload = {
        **envelope,
        "config": "A",
        "config_title": "Config A — AssembleProjectContext + AskKnowledge",
        "spike": "734-planning-time-change-impact",
        "dataset": {
            "root": str(dataset.root),
            "corpus_sha256": dataset.corpus_sha256,
            "item_count": len(dataset.corpus),
            "integrity_status": dataset.integrity_status,
            "is_private": dataset.is_private,
        },
        "workspace_id": WORKSPACE_ID,
        "project_id": project.project_id,
        "workspace_dir": str(workspace),
        "providers": {
            "chat_provider": "openrouter",
            "chat_model": openrouter["chat_model"],
            "embedding_provider": "openrouter",
            "embedding_model": openrouter["embedding_model"],
        },
        "index": index_meta,
        "pins": pins,
        "gates": {
            "exploratory": {
                "allowed": exploratory_gate.allowed,
                "reasons": list(exploratory_gate.reasons),
                "acceptance_inconclusive": exploratory_gate.acceptance_inconclusive,
            },
            "acceptance": {
                "allowed": acceptance_gate.allowed,
                "reasons": list(acceptance_gate.reasons),
                "acceptance_inconclusive": acceptance_gate.acceptance_inconclusive,
            },
        },
        "cases": case_results,
        "summary": {
            **summarize_outcomes(case_results),
            "ok": sum(1 for c in case_results if c.get("status") == "ok"),
            "execution_failures": sum(
                1 for c in case_results if c.get("execution_failure")
            ),
        },
        "blockers": list(acceptance_gate.reasons)
        + (
            ["eligible_core=0 — acceptance remains INCONCLUSIVE"]
            if acceptance_gate.acceptance_inconclusive
            else []
        )
        + [
            f"index failure: {f['source_id']} ({f['stage']})"
            for f in index_meta["failures"][:20]
        ],
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }

    out_path = Path(args.output).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(_json_safe(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {"phase": "done", "output": str(out_path), "summary": payload["summary"]}
        ),
        flush=True,
    )
    return 0 if payload["summary"]["execution_failures"] == 0 else 2


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Config A exploratory smoke/benchmark for #734"
    )
    parser.add_argument(
        "--workspace-dir",
        default=str(SPIKE_EVAL / ".run" / "config_a_workspace"),
        help="Isolated eval workspace (catalog/auth/chroma); do not commit",
    )
    parser.add_argument(
        "--output",
        default=str(
            REPO
            / "docs"
            / "spikes"
            / "734-planning-time-change-impact"
            / "deliverables"
            / "config_a_exploratory_results.json"
        ),
        help="Exploratory results JSON (separate from acceptance)",
    )
    parser.add_argument(
        "--case-ids",
        nargs="+",
        default=None,
        help="Case issue keys (default: 5 smoke tickets)",
    )
    parser.add_argument(
        "--max-docs",
        type=int,
        default=None,
        help="Cap indexed documents (always includes cases + one-hop relations)",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Alias for default 5-case smoke set",
    )
    parser.add_argument(
        "--skip-index",
        action="store_true",
        help="Reuse an existing workspace index without re-ingesting documents",
    )
    args = parser.parse_args()
    if args.smoke and args.case_ids is None:
        args.case_ids = list(DEFAULT_SMOKE_IDS)
    # Smoke defaults to indexing case+one-hop closure (+buffer). Full corpus:
    # omit --smoke or pass an explicit --max-docs / leave max-docs unset without --smoke.
    if args.smoke and args.max_docs is None:
        args.max_docs = 50
    raise SystemExit(run(args))


if __name__ == "__main__":
    main()
