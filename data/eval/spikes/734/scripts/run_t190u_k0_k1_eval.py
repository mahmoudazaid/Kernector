#!/usr/bin/env python3
"""t190u exploratory K0/K1 Hybrid RAG evaluation for #733.

Evaluation-only. Loads the existing OpenRouter credential into an isolated
eval runtime, indexes the ShopNova snapshot with 4096-dimensional embeddings,
and runs K0/K1 on the predetermined t185u five-case subset.

Does not mutate the live workspace, replace keys, modify Ground Truth,
rebuild Graphify graphs, rerun oasdiff, or merge.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO = Path(__file__).resolve().parents[5]
SCRIPTS = Path(__file__).resolve().parent
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
EVAL_ROOT = REPO / "data" / "eval"
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO), str(EVAL_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from run_config_a_exploratory import (  # noqa: E402
    _parse_commented_env,
    _seed_system_ai,
    install_deepseek_eval_inference,
)
from run_t177u_native_graphify_eval import (  # noqa: E402
    dump_json,
    load_cases,
    parse_answer,
    score_sessions,
    utc_now,
)

RUN_DIR = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t190u"
T185U_DIR = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t185u"
DELIVERABLE = SPIKE_EVAL / "deliverables" / "733"
HISTORY = DELIVERABLE / "history" / "previous_runs"
CANONICAL = DELIVERABLE / "comparative_dashboard.html"
GRAPHIFY = REPO / ".venv" / "bin" / "graphify"
SN_SNAP = SPIKE_EVAL / ".run" / "snapshots" / "shopnova_v1"
SN_GRAPH = (
    SPIKE_EVAL
    / ".run"
    / "graphify"
    / "shopnova_snapshot_v1_codeonly"
    / "graphify-out"
    / "graph.json"
)
WORKSPACE = SPIKE_EVAL / ".run" / "t190u_k0k1_workspace"
WORKSPACE_ID = "spike734-t190u"
CHROMA_COLLECTION = "spike734_t190u"
CHAT_MODEL = "deepseek/deepseek-v4.1-flash"
EMBEDDING_MODEL = "qwen/qwen3-embedding-8b"
PREDECLARED_SUBSET = ("PROS-001", "PROS-004", "PROS-008", "PROS-009", "PROS-012")
LIVE_CATALOG = REPO / "data" / "catalog" / "catalog.sqlite"
LIVE_CHROMA = REPO / "data" / "chroma" / "6c6f63616c" / "chroma.sqlite3"
RETRIEVAL_LIMIT = 5
CHAT_MAX_TOKENS = 2048
GRAPHIFY_OUTPUT_LIMIT = 8000
SOURCE_READ_LIMIT = 12000
EMBED_UNIT_COST_USD_PER_TOKEN = 1e-8
SKIP_PREFIXES = ("graphify-out/",)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Hex digest, or empty string if the file is missing.
    """
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def live_store_fingerprint() -> dict[str, Any]:
    """Fingerprint live catalog and Chroma stores without reading secrets.

    Returns:
        dict[str, Any]: Live-store hashes and row counts.
    """
    catalog_docs = None
    catalog_profiles = None
    catalog_defaults = None
    if LIVE_CATALOG.is_file():
        con = sqlite3.connect(f"file:{LIVE_CATALOG}?mode=ro", uri=True)
        try:
            catalog_docs = con.execute(
                "SELECT count(*) FROM catalog_documents"
            ).fetchone()[0]
            catalog_profiles = con.execute(
                "SELECT count(*) FROM workspace_ai_profiles"
            ).fetchone()[0]
            catalog_defaults = con.execute(
                "SELECT count(*) FROM system_ai_defaults"
            ).fetchone()[0]
        finally:
            con.close()
    return {
        "catalog_sha256": sha256_file(LIVE_CATALOG),
        "chroma_sha256": sha256_file(LIVE_CHROMA),
        "catalog_documents": catalog_docs,
        "workspace_ai_profiles": catalog_profiles,
        "system_ai_defaults": catalog_defaults,
    }


def resolve_openrouter_memory() -> dict[str, str]:
    """Resolve the existing OpenRouter credential into process memory.

    Returns:
        dict[str, str]: API key, base URL, and owner-specified models.

    Raises:
        SystemExit: If the existing key or base URL is absent.
    """
    file_vals = _parse_commented_env(REPO / ".env")
    api_key = (
        os.environ.get("OPENROUTER_API_KEY")
        or file_vals.get("OPENROUTER_API_KEY")
        or ""
    ).strip()
    base_url = (
        os.environ.get("OPENROUTER_BASE_URL")
        or file_vals.get("OPENROUTER_BASE_URL")
        or ""
    ).strip()
    if not api_key:
        raise SystemExit("existing OpenRouter key not found in env or .env")
    if not base_url:
        raise SystemExit("OPENROUTER_BASE_URL missing from env or .env")
    return {
        "api_key": api_key,
        "base_url": base_url,
        "chat_model": CHAT_MODEL,
        "embedding_model": EMBEDDING_MODEL,
        "key_present": "true",
        "key_length": str(len(api_key)),
        "key_prefix_ok": str(api_key.startswith("sk-or-")),
    }


def snapshot_files() -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Inventory ingestible ShopNova snapshot files.

    Returns:
        tuple[list[dict[str, Any]], list[str], list[str]]: Ingestible files,
        skipped empty paths, and skipped non-source paths.
    """
    ingestible: list[dict[str, Any]] = []
    skipped_empty: list[str] = []
    skipped_other: list[str] = []
    for path in sorted(SN_SNAP.rglob("*")):
        if not path.is_file():
            continue
        rel = str(path.relative_to(SN_SNAP)).replace("\\", "/")
        if rel.startswith(SKIP_PREFIXES):
            skipped_other.append(rel)
            continue
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            skipped_empty.append(rel)
            continue
        ingestible.append(
            {
                "path": rel,
                "bytes": path.stat().st_size,
                "chars": len(text),
            }
        )
    return ingestible, skipped_empty, skipped_other


def estimate_index_cost() -> dict[str, Any]:
    """Estimate snapshot indexing cost before embedding API consumption.

    Returns:
        dict[str, Any]: File, chunk, token, and cost estimates.
    """
    from application.chunking import chunk_document
    from domain.knowledge import SourceDocument, SourceMetadata, SourceReference

    ingestible, skipped_empty, skipped_other = snapshot_files()
    chars = 0
    chunks = 0
    for row in ingestible:
        text = (SN_SNAP / row["path"]).read_text(encoding="utf-8")
        chars += len(text)
        document = SourceDocument(
            metadata=SourceMetadata(
                reference=SourceReference(
                    source_id=row["path"], source_type="source_file"
                ),
                title=row["path"],
                content_format="text/plain",
            ),
            content=text,
        )
        chunks += len(
            chunk_document(document, chunk_size=500, chunk_overlap=50)
        )
    est_tokens = round(chars / 4)
    est_cost = round(est_tokens * EMBED_UNIT_COST_USD_PER_TOKEN, 8)
    query_tokens = 5 * 2 * 32
    query_cost = round(query_tokens * EMBED_UNIT_COST_USD_PER_TOKEN, 8)
    chat_tokens = 10 * 3500
    return {
        "estimated_at": utc_now(),
        "corpus": "shopnova_snapshot_v1",
        "excluded": skipped_other,
        "skipped_empty": skipped_empty,
        "ingestible_files": len(ingestible),
        "chars": chars,
        "production_chunks_500_50": chunks,
        "estimated_embed_tokens": est_tokens,
        "embed_unit_cost_usd_per_token": EMBED_UNIT_COST_USD_PER_TOKEN,
        "unit_cost_basis": "t188u live embedding probe: 8 tokens cost 8e-08 USD",
        "estimated_index_embed_cost_usd": est_cost,
        "estimated_query_embed_cost_usd": query_cost,
        "estimated_chat_tokens_upper": chat_tokens,
        "estimated_total_eval_cost_note": (
            "Index embeddings are well below $0.01. Chat cost is measured "
            "after K0/K1. ERPNext/Frappe 11k-file indexing was not required "
            "because the five prospective cases are ShopNova-only."
        ),
        "erpnext_frappe_index": "not_required_for_this_subset",
        "live_catalog_used": False,
        "lexical_substituted": False,
    }


def openrouter_credit(api_key: str) -> dict[str, Any]:
    """Read OpenRouter credit metadata without printing the key.

    Args:
        api_key (str): Existing OpenRouter API key.

    Returns:
        dict[str, Any]: HTTP status and remaining credit fields.
    """
    request = Request(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
            data = payload.get("data") or {}
            return {
                "http_status": getattr(response, "status", 200),
                "limit": data.get("limit"),
                "limit_remaining": data.get("limit_remaining"),
                "usage": data.get("usage"),
                "is_free_tier": data.get("is_free_tier"),
            }
    except HTTPError as exc:
        return {"http_status": exc.code, "error": "key_lookup_failed"}
    except URLError:
        return {"http_status": None, "error": "key_lookup_unreachable"}


def isolate_runtime() -> dict[str, str]:
    """Point Kernector storage at the isolated t190u evaluation workspace.

    Returns:
        dict[str, str]: Isolated workspace identity. Secrets are omitted.
    """
    file_vals = _parse_commented_env(REPO / ".env")
    master_key_b64 = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or file_vals.get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or ""
    ).strip()
    key_version = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION")
        or file_vals.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION")
        or "1"
    ).strip()
    if not master_key_b64:
        raise SystemExit("WORKSPACE_CREDENTIAL_MASTER_KEY required")
    master_key = base64.b64decode(master_key_b64, validate=True)
    if len(master_key) != 32:
        raise SystemExit("WORKSPACE_CREDENTIAL_MASTER_KEY must decode to 32 bytes")
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    (WORKSPACE / "chroma").mkdir(exist_ok=True)
    (WORKSPACE / "uploads").mkdir(exist_ok=True)
    os.environ["DOCUMENT_CATALOG_SQL_PATH"] = str(WORKSPACE / "catalog.sqlite")
    os.environ["DOCUMENT_CATALOG_WORKSPACE_ID"] = WORKSPACE_ID
    os.environ["DOCUMENT_UPLOAD_BLOB_PATH"] = str(WORKSPACE / "uploads")
    os.environ["AUTH_SQL_PATH"] = str(WORKSPACE / "auth.sqlite")
    os.environ["CHROMA_PERSIST_PATH"] = str(WORKSPACE / "chroma")
    os.environ["CHROMA_COLLECTION"] = CHROMA_COLLECTION
    os.environ["WORKSPACE_CREDENTIAL_MASTER_KEY"] = master_key_b64
    os.environ["WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION"] = key_version
    os.environ.pop("WORKSPACE_AI_ENV_FALLBACK", None)
    os.environ.pop("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    return {
        "workspace_id": WORKSPACE_ID,
        "chroma_collection": CHROMA_COLLECTION,
        "master_key_present": "true",
        "key_version": key_version,
    }


def seed_isolated_ai(openrouter: Mapping[str, str]) -> dict[str, Any]:
    """Seed isolated System AI defaults and workspace AI profiles.

    Args:
        openrouter (Mapping[str, str]): In-memory OpenRouter settings.

    Returns:
        dict[str, Any]: Non-secret profile evidence.
    """
    from domain.providers.profiles import ProfileStatus, new_profile_id
    from infrastructure.config import load_settings
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_profiles import SqlProfileStore
    from infrastructure.providers.sql_store import SqlCredentialStore

    isolate_runtime()
    settings = load_settings()
    catalog_path = Path(os.environ["DOCUMENT_CATALOG_SQL_PATH"])
    master_key = base64.b64decode(
        os.environ["WORKSPACE_CREDENTIAL_MASTER_KEY"], validate=True
    )
    _seed_system_ai(
        catalog_path,
        api_key=openrouter["api_key"],
        chat_model=CHAT_MODEL,
        embedding_model=EMBEDDING_MODEL,
        base_url=openrouter["base_url"],
        master_key=master_key,
    )
    crypto = SecretCrypto(
        master_key=master_key,
        key_version=int(os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION") or "1"),
    )
    cred_store = SqlCredentialStore(catalog_path, WORKSPACE_ID, crypto=crypto)
    existing = cred_store.get_active("openrouter")
    if existing is None:
        cred = cred_store.insert_active(
            credential_id="cred_t190u_openrouter",
            provider="openrouter",
            plaintext_secret=openrouter["api_key"],
            key_hint="set",
            created_by="usr_t190u",
        )
        credential_id = cred.credential_id if hasattr(cred, "credential_id") else cred.id
    else:
        credential_id = (
            existing.credential_id
            if hasattr(existing, "credential_id")
            else existing.id
        )
    profiles = SqlProfileStore(catalog_path, WORKSPACE_ID)
    for purpose, model_id in (
        ("chat", CHAT_MODEL),
        ("embedding", EMBEDDING_MODEL),
    ):
        profiles.upsert(
            profile_id=new_profile_id(),
            purpose=purpose,
            provider="openrouter",
            model_id=model_id,
            base_url=openrouter["base_url"],
            credential_id=credential_id,
            parameters={"temperature": 0.0} if purpose == "chat" else {},
            status=ProfileStatus.ACTIVE,
        )
    from composition.providers.deployment_ai_promotion import promote_from_settings
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )

    promotion = promote_from_settings(settings, from_workspace=WORKSPACE_ID)
    repo = SqlSystemAiProvidersRepository(catalog_path, crypto=crypto)
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model=CHAT_MODEL,
        embedding_provider="openrouter",
        embedding_model=EMBEDDING_MODEL,
    )
    chat = profiles.get("chat")
    embedding = profiles.get("embedding")
    return {
        "workspace_id": WORKSPACE_ID,
        "system_ai_chat_model": CHAT_MODEL,
        "system_ai_embedding_model": EMBEDDING_MODEL,
        "workspace_chat_model": None if chat is None else chat.model_id,
        "workspace_embedding_model": None if embedding is None else embedding.model_id,
        "workspace_profiles": 0 if chat is None else 2,
        "deployment_promotion_completed": bool(promotion.completed),
        "catalog_sql": "isolated",
        "live_workspace_mutated": False,
        "env_key_exported": False,
        "settings_openrouter_key_present": bool(settings.openrouter.api_key),
    }


def build_snapshot_documents() -> list[Any]:
    """Build SourceDocument rows for the ShopNova snapshot.

    Returns:
        list[Any]: Ingestible source documents.
    """
    from domain.knowledge import SourceDocument, SourceMetadata, SourceReference

    ingestible, _empty, _other = snapshot_files()
    now = datetime.now(timezone.utc)
    documents = []
    for row in ingestible:
        rel = str(row["path"])
        text = (SN_SNAP / rel).read_text(encoding="utf-8")
        suffix = Path(rel).suffix.lower()
        content_format = {
            ".md": "markdown",
            ".json": "json",
            ".py": "python",
            ".js": "javascript",
            ".css": "css",
            ".toml": "toml",
        }.get(suffix, "text/plain")
        documents.append(
            SourceDocument(
                metadata=SourceMetadata(
                    reference=SourceReference(
                        source_id=rel, source_type="source_file"
                    ),
                    title=rel,
                    provider="shopnova_snapshot",
                    content_format=content_format,
                    updated_at=now,
                    extra={"file_name": Path(rel).name, "snapshot_path": rel},
                ),
                content=text,
            )
        )
    return documents


def chroma_dimension() -> dict[str, Any]:
    """Inspect the isolated Chroma collection dimension.

    Returns:
        dict[str, Any]: Collection name, embedding count, and dimension.
    """
    chroma_db = WORKSPACE / "chroma"
    sqlite_files = list(chroma_db.rglob("chroma.sqlite3"))
    if not sqlite_files:
        return {"found": False}
    db = sqlite_files[0]
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        collections = [
            row[0]
            for row in con.execute("SELECT name FROM collections")
        ]
        count = con.execute("SELECT count(*) FROM embeddings").fetchone()[0]
        dim = None
        try:
            row = con.execute(
                "SELECT dimension FROM collections WHERE name = ?",
                (CHROMA_COLLECTION,),
            ).fetchone()
            if row:
                dim = row[0]
        except sqlite3.Error:
            dim = None
        if dim is None:
            try:
                blob = con.execute(
                    "SELECT embedding FROM embeddings LIMIT 1"
                ).fetchone()
                if blob and blob[0] is not None:
                    dim = len(blob[0]) // 4 if isinstance(blob[0], (bytes, bytearray)) else None
            except sqlite3.Error:
                dim = None
    finally:
        con.close()
    return {
        "found": True,
        "collections": collections,
        "embedding_count": count,
        "dimension": dim,
    }


def index_snapshot() -> dict[str, Any]:
    """Ingest the snapshot-bound corpus through production Hybrid RAG ingest.

    Returns:
        dict[str, Any]: Index build evidence.
    """
    from application.chunking import CHUNKER_VERSION
    from application.contracts import IngestRequest
    from composition.container import (
        build_document_catalog,
        build_ingest_knowledge,
        build_processing_profile,
    )
    from composition.providers.runtime import build_workspace_ai_runtime
    from domain.knowledge import (
        CatalogDocument,
        CatalogStatus,
        fingerprint_metadata,
        fingerprint_text,
    )
    from infrastructure.config import load_settings

    openrouter = resolve_openrouter_memory()
    seed_evidence = seed_isolated_ai(openrouter)
    settings = load_settings()
    ai_runtime = build_workspace_ai_runtime(settings, workspace_id=WORKSPACE_ID)
    resolved_embed = ai_runtime.resolved("embedding")
    resolved_chat = ai_runtime.resolved("chat")
    ingest = build_ingest_knowledge(
        settings, workspace_id=WORKSPACE_ID, ai_runtime=ai_runtime
    )
    catalog = build_document_catalog(settings, workspace_id=WORKSPACE_ID)
    profile = build_processing_profile(
        settings, workspace_id=WORKSPACE_ID, ai_runtime=ai_runtime
    )
    documents = build_snapshot_documents()
    failures: list[dict[str, str]] = []
    indexed = 0
    chunks = 0
    embedded = 0
    reused = 0
    started = time.perf_counter()
    now = datetime.now(timezone.utc)
    # One document per request. A 25-file first batch failed with a classified
    # model-unavailable error; later smaller files succeeded. Resume skips READY
    # rows that already match the current processing fingerprint.
    for doc in documents:
        existing = catalog.get(doc.reference)
        if (
            existing is not None
            and existing.status is CatalogStatus.READY
            and existing.content_fingerprint == fingerprint_text(doc.content)
            and existing.processing_fingerprint == profile.fingerprint
        ):
            indexed += 1
            chunks += int(existing.chunk_count or 0)
            reused += int(existing.chunk_count or 0)
            continue
        last_error = ""
        response = None
        for attempt in range(3):
            try:
                response = ingest.execute(IngestRequest(documents=[doc]))
                last_error = ""
                break
            except Exception as exc:
                last_error = str(exc)
                time.sleep(1.5 * (attempt + 1))
        if response is None:
            failures.append(
                {
                    "source_id": doc.reference.source_id,
                    "stage": "ingest",
                    "error": last_error,
                }
            )
            continue
        indexed += len(response.accepted_ids)
        chunks += int(response.chunk_count)
        embedded += int(response.chunks_embedded)
        reused += int(response.chunks_reused)
        catalog.upsert(
            CatalogDocument(
                reference=doc.reference,
                file_name=str(doc.metadata.extra.get("file_name") or doc.source_id),
                title=doc.metadata.title,
                content_format=doc.metadata.content_format,
                status=CatalogStatus.READY,
                created_at=now,
                updated_at=now,
                chunk_count=int(response.chunk_count),
                error=None,
                content_fingerprint=fingerprint_text(doc.content),
                metadata_fingerprint=fingerprint_metadata(doc.metadata),
                processing_fingerprint=profile.fingerprint,
            )
        )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    dim = chroma_dimension()
    return {
        "indexed_at": utc_now(),
        "workspace_id": WORKSPACE_ID,
        "resolved_chat_provider": resolved_chat.provider,
        "resolved_chat_model": resolved_chat.model_id,
        "resolved_embedding_provider": resolved_embed.provider,
        "resolved_embedding_model": resolved_embed.model_id,
        "processing_embedding_model": profile.embedding_model,
        "chunker_version": CHUNKER_VERSION,
        "requested_documents": len(documents),
        "indexed_documents": indexed,
        "chunk_count": chunks,
        "chunks_embedded": embedded,
        "chunks_reused": reused,
        "failures": failures,
        "elapsed_ms": elapsed_ms,
        "chroma": dim,
        "hybrid_enabled": settings.retrieval.hybrid_enabled,
        "hybrid_alpha": settings.retrieval.hybrid_alpha,
        "retrieval_limit": RETRIEVAL_LIMIT,
        "seed": seed_evidence,
        "live_catalog_used": False,
        "config_a_index_used": False,
        "lexical_substituted": False,
        "graphify_rebuilt": False,
    }


def format_hits(hits: list[Any]) -> tuple[str, list[str]]:
    """Format Hybrid RAG hits for the chat prompt.

    Args:
        hits (list[Any]): Scored retrieval hits.

    Returns:
        tuple[str, list[str]]: Prompt block and unique source paths.
    """
    lines: list[str] = []
    paths: list[str] = []
    for index, hit in enumerate(hits, start=1):
        chunk = getattr(hit, "chunk", hit)
        metadata = getattr(chunk, "metadata", None)
        source_id = ""
        if metadata is not None:
            source_id = str(getattr(metadata, "source_id", "") or "")
        content = str(getattr(chunk, "content", "") or "")
        score = getattr(hit, "score", None)
        if source_id and source_id not in paths:
            paths.append(source_id)
        lines.append(
            f"[hit {index} score={score} path={source_id}]\n{content}"
        )
    return "\n\n".join(lines), paths


def read_snapshot_file(rel: str) -> str:
    """Read a snapshot file if it is inside the snapshot extract.

    Args:
        rel (str): Snapshot-relative path.

    Returns:
        str: File content or an error marker.
    """
    candidate = (SN_SNAP / rel).resolve()
    try:
        candidate.relative_to(SN_SNAP.resolve())
    except ValueError:
        return "path_outside_snapshot"
    if not candidate.is_file():
        return "missing"
    text = candidate.read_text(encoding="utf-8")
    if len(text) > SOURCE_READ_LIMIT:
        return text[:SOURCE_READ_LIMIT] + "\n[truncated]"
    return text


def run_graphify_query(question: str) -> dict[str, Any]:
    """Run official Graphify query against the reused ShopNova snapshot graph.

    Args:
        question (str): Case query.

    Returns:
        dict[str, Any]: Command, elapsed time, and truncated output.
    """
    command = [
        str(GRAPHIFY),
        "query",
        question,
        "--graph",
        str(SN_GRAPH),
    ]
    started = time.perf_counter()
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    output = (completed.stdout or "") + (
        ("\n" + completed.stderr) if completed.stderr else ""
    )
    truncated = output[:GRAPHIFY_OUTPUT_LIMIT]
    return {
        "command": "graphify query <question> --graph <shopnova_snapshot_graph>",
        "returncode": completed.returncode,
        "elapsed_ms": elapsed_ms,
        "output": truncated,
        "truncated": len(output) > GRAPHIFY_OUTPUT_LIMIT,
    }


ANSWER_SYSTEM = """You are evaluating a proposed ShopNova change against retrieved source evidence.
Return ONLY a JSON object with keys:
answer, impacted_files, dependencies, citations, unknown.
impacted_files is a list of snapshot-relative paths.
dependencies is a list of {source, target, kind} objects.
citations is a list of {path, line, quote} objects grounded in the evidence.
unknown is a list of strings.
Do not invent files that are not supported by the provided evidence.
Use snapshot-relative paths such as shopnova/public/js/sre_list.js.
"""


def complete_json(chat_model: Any, user_text: str) -> dict[str, Any]:
    """Call the isolated chat profile and parse JSON.

    Args:
        chat_model (Any): Isolated workspace/system chat model.
        user_text (str): User prompt.

    Returns:
        dict[str, Any]: Parsed answer plus usage and latency.
    """
    from domain.models import Message

    started = time.perf_counter()
    result = chat_model.complete(
        ANSWER_SYSTEM,
        [Message(role="user", content=user_text)],
        {"temperature": 0.0, "max_tokens": CHAT_MAX_TOKENS},
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    usage = result.usage
    return {
        "answer_text": result.content,
        "parsed": parse_answer(result.content),
        "elapsed_ms": result.latency_ms or elapsed_ms,
        "model": result.model,
            "usage": {
            "prompt_tokens": None if usage is None else usage.prompt_tokens,
            "completion_tokens": None if usage is None else usage.completion_tokens,
            "total_tokens": None if usage is None else usage.total_tokens,
            "input_tokens": None if usage is None else usage.prompt_tokens,
            "output_tokens": None if usage is None else usage.completion_tokens,
            "cost": None if usage is None else usage.cost,
        },
    }


def run_config(config_id: str) -> dict[str, Any]:
    """Run K0 or K1 on the predetermined five-case subset.

    Args:
        config_id (str): ``K0`` or ``K1``.

    Returns:
        dict[str, Any]: Session payload.
    """
    from application.contracts import RetrieveRequest
    from composition.container import build_retrieve_knowledge
    from composition.providers.runtime import build_workspace_ai_runtime
    from infrastructure.config import load_settings

    if config_id not in {"K0", "K1"}:
        raise SystemExit(f"unsupported config {config_id}")
    openrouter = resolve_openrouter_memory()
    isolate_runtime()
    install_deepseek_eval_inference(CHAT_MODEL)
    settings = load_settings()
    ai_runtime = build_workspace_ai_runtime(settings, workspace_id=WORKSPACE_ID)
    retrieve = build_retrieve_knowledge(
        settings, workspace_id=WORKSPACE_ID, ai_runtime=ai_runtime
    )
    chat_model = ai_runtime.chat_model()
    cases = {str(row["case_id"]): row for row in load_cases()}
    sessions: list[dict[str, Any]] = []
    partial_path = RUN_DIR / f"{config_id.lower()}_sessions.partial.json"
    for case_id in PREDECLARED_SUBSET:
        case = cases[case_id]
        query = str(case["query"])
        started = time.perf_counter()
        retrieve_started = time.perf_counter()
        response = retrieve.execute(
            RetrieveRequest(query=query, retrieval_limit=RETRIEVAL_LIMIT)
        )
        retrieve_ms = int((time.perf_counter() - retrieve_started) * 1000)
        hit_block, hit_paths = format_hits(list(response.hits))
        source_blocks = []
        for rel in hit_paths:
            source_blocks.append(f"## {rel}\n{read_snapshot_file(rel)}")
        graphify_trace = None
        graphify_commands: list[str] = []
        if config_id == "K1":
            graphify_trace = run_graphify_query(query)
            graphify_commands.append(str(graphify_trace["command"]))
        prompt_parts = [
            f"Case: {case_id}",
            f"Proposed change: {query}",
            "Hybrid RAG hits (production RetrieveKnowledge, limit 5):",
            hit_block or "[no hits]",
            "Retrieved source files:",
            "\n\n".join(source_blocks) or "[none]",
        ]
        if graphify_trace is not None:
            prompt_parts.extend(
                [
                    "Graphify query output from the reused ShopNova snapshot graph:",
                    str(graphify_trace.get("output") or ""),
                ]
            )
        prompt_parts.append("Return the JSON object now.")
        completion = complete_json(chat_model, "\n\n".join(prompt_parts))
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        usage = completion["usage"]
        session = {
            "case_id": case_id,
            "config_id": config_id,
            "query": query,
            "answer_text": completion["answer_text"],
            "elapsed_ms": elapsed_ms,
            "retrieve_ms": retrieve_ms,
            "total_cost_usd": usage.get("cost"),
            "usage": usage,
            "model": completion["model"],
            "retrieved_paths": hit_paths,
            "retrieve_hit_count": len(list(response.hits)),
            "graphify_used": config_id == "K1",
            "graphify_commands": graphify_commands,
            "graphify_trace": graphify_trace,
            "tools": (
                [{"name": "hybrid_rag"}, {"name": "read_retrieved_source"}]
                + ([{"name": "graphify_query"}] if config_id == "K1" else [])
            ),
            "num_turns": 1,
            "chat_model": CHAT_MODEL,
            "embedding_model": EMBEDDING_MODEL,
            "lexical_substituted": False,
        }
        sessions.append(session)
        dump_json(
            partial_path,
            {
                "config_id": config_id,
                "cases": sessions,
                "updated_at": utc_now(),
            },
        )
    payload = {
        "config_id": config_id,
        "subset": list(PREDECLARED_SUBSET),
        "chat_model": CHAT_MODEL,
        "embedding_model": EMBEDDING_MODEL,
        "cases": sessions,
        "completed_at": utc_now(),
        "key_source": "existing_commented_or_env_in_memory",
        "key_present": openrouter["key_present"],
    }
    dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
    return payload


def score_config(config_id: str) -> dict[str, Any]:
    """Score a completed K0 or K1 session payload.

    Args:
        config_id (str): ``K0`` or ``K1``.

    Returns:
        dict[str, Any]: Diagnostic scores.
    """
    path = RUN_DIR / f"{config_id.lower()}_sessions.json"
    sessions = json.loads(path.read_text(encoding="utf-8"))
    scored = score_sessions(config_id, sessions)
    dump_json(RUN_DIR / f"{config_id.lower()}_scores.json", scored)
    return scored


def archive_active_dashboard() -> dict[str, Any]:
    """Archive the current t185u dashboard without altering historical hashes.

    Returns:
        dict[str, Any]: Archive record.
    """
    import shutil

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = HISTORY / f"733-t190u-prearchive-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CANONICAL, dest / "comparative_dashboard.html")
    record = {
        "archived_at": utc_now(),
        "dir": dest.name,
        "files": ["comparative_dashboard.html"],
        "source_hash": sha256_file(CANONICAL),
    }
    dump_json(dest / "archive_manifest.json", record)
    dump_json(RUN_DIR / "dashboard_archive.json", record)
    return record


def main() -> None:
    """Run declared t190u K0/K1 evaluation stages.

    Raises:
        SystemExit: If a required session payload is incomplete.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--index", action="store_true")
    parser.add_argument("--run", choices=("K0", "K1", "both"))
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--archive-dashboard", action="store_true")
    parser.add_argument("--fingerprint-live", action="store_true")
    args = parser.parse_args()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    dump_json(
        RUN_DIR / "subset_declaration.json",
        {
            "declared_at": utc_now(),
            "subset": list(PREDECLARED_SUBSET),
            "reused_from": "t185u",
            "held_out_included": False,
            "chat_model": CHAT_MODEL,
            "embedding_model": EMBEDDING_MODEL,
            "note": (
                "K0/K1 use isolated Kernector Hybrid RAG and DeepSeek chat. "
                "They are not mixed with N0s/N1s Claude Code scores."
            ),
        },
    )
    if args.fingerprint_live:
        dump_json(RUN_DIR / "live_store_before.json", live_store_fingerprint())
    if args.estimate:
        openrouter = resolve_openrouter_memory()
        estimate = estimate_index_cost()
        estimate["credit_before"] = openrouter_credit(openrouter["api_key"])
        estimate["key_present"] = True
        estimate["key_replaced"] = False
        dump_json(RUN_DIR / "index_cost_estimate.json", estimate)
        print(json.dumps({k: estimate[k] for k in estimate if k != "credit_before"}))
        print(json.dumps({"credit_before": estimate["credit_before"]}))
    if args.index:
        live_before = live_store_fingerprint()
        dump_json(RUN_DIR / "live_store_before.json", live_before)
        result = index_snapshot()
        live_after = live_store_fingerprint()
        result["live_store_unchanged"] = live_before == live_after
        dump_json(RUN_DIR / "index_build.json", result)
        dump_json(RUN_DIR / "live_store_after_index.json", live_after)
        print(
            json.dumps(
                {
                    "indexed_documents": result["indexed_documents"],
                    "chunk_count": result["chunk_count"],
                    "failures": result["failures"],
                    "chroma": result["chroma"],
                    "live_store_unchanged": result["live_store_unchanged"],
                    "resolved_embedding_model": result["resolved_embedding_model"],
                    "resolved_chat_model": result["resolved_chat_model"],
                }
            )
        )
        if result["failures"] or result["indexed_documents"] != result["requested_documents"]:
            raise SystemExit("snapshot index incomplete")
        dim = (result.get("chroma") or {}).get("dimension")
        if dim not in (4096, None):
            raise SystemExit(f"unexpected embedding dimension {dim}")
    if args.run:
        configs = ("K0", "K1") if args.run == "both" else (args.run,)
        for config_id in configs:
            payload = run_config(config_id)
            if len(payload.get("cases") or []) != len(PREDECLARED_SUBSET):
                raise SystemExit(f"{config_id} incomplete")
            print(json.dumps({"config_id": config_id, "cases": len(payload["cases"])}))
    if args.score:
        summaries = {}
        for config_id in ("K0", "K1"):
            scored = score_config(config_id)
            summaries[config_id] = scored.get("summary")
        live_after = live_store_fingerprint()
        dump_json(RUN_DIR / "live_store_after_eval.json", live_after)
        dump_json(
            RUN_DIR / "k0_k1_summary.json",
            {
                "scored_at": utc_now(),
                "K0": summaries["K0"],
                "K1": summaries["K1"],
                "live_store_after": live_after,
            },
        )
        print(json.dumps(summaries))
    if args.archive_dashboard:
        print(json.dumps(archive_active_dashboard()))


if __name__ == "__main__":
    main()
