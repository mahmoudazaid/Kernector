"""Bind Graphify indexes to immutable source snapshots and clean pins."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from shared.snapshots.capture_source_snapshot import DEFAULT_ROOTS, EVAL_ROOT
from shared.snapshots.graphify_binding import GraphifyBindingError, bind_graphify_index
from shared.snapshots.source_snapshot import dump_json, load_snapshot_manifest

GRAPHIFY_RUN = EVAL_ROOT / "spikes" / "734" / ".run" / "graphify"
SNAPSHOT_EXTRACT = EVAL_ROOT / "spikes" / "734" / ".run" / "snapshots" / "shopnova_v1"
GRAPHIFY_VERSION = "0.9.130"

HISTORICAL_INDEXES = (
    ("shopnova_source", "shopnova", "local_ast", ""),
    ("shopnova_codeonly", "shopnova", "local_ast", ""),
    ("t76u_shopnova_codeonly", "shopnova", "local_ast", ""),
    ("t81u_shopnova_codeonly", "shopnova", "local_ast", ""),
    ("t81u_shopnova_semantic", "shopnova", "semantic", "qwen"),
    ("t137u_shopnova_codeonly", "shopnova", "local_ast", ""),
    ("t137u_shopnova_semantic_qwen", "shopnova", "semantic", "qwen"),
    ("erpnext_source", "erpnext", "local_ast", ""),
    ("t137u_erpnext_semantic_qwen", "erpnext", "semantic", "qwen"),
    ("frappe_source", "frappe", "local_ast", ""),
    ("t137u_frappe_codeonly", "frappe", "local_ast", ""),
    ("t137u_frappe_semantic_qwen", "frappe", "semantic", "qwen"),
)

UNBINDABLE_INDEXES = (
    "fixture",
    "merged_shopnova_erpnext_frappe",
    "shopnova_docs",
    "t76u_reports",
    "t81u_erpnext_semantic",
    "t81u_shopnova_semantic_report",
    "t137u_merged",
)


def pin_as_snapshot_manifest(pin: dict[str, Any]) -> dict[str, Any]:
    """Adapt a clean dependency pin to the snapshot-manifest shape.

    Args:
        pin (dict[str, Any]): Clean pin verification record.

    Returns:
        dict[str, Any]: Manifest-like document with ``files`` inventory.
    """
    hashes = pin.get("file_hashes") or {}
    return {
        "snapshot_id": pin.get("pin_id"),
        "content_tree_sha256": pin.get("content_tree_sha256"),
        "files": [
            {"path": path, "sha256": digest} for path, digest in sorted(hashes.items())
        ],
    }


def _load_bindings_inputs(eval_root: Path) -> dict[str, dict[str, Any]]:
    shopnova = load_snapshot_manifest(
        eval_root / "datasets" / "shopnova" / "source_snapshots" / "v1" / "manifest.json"
    )
    erpnext = load_snapshot_manifest(
        eval_root / "datasets" / "erpnext" / "source_snapshots" / "v1" / "manifest.json"
    )
    frappe = json.loads(
        (
            eval_root / "datasets" / "frappe" / "source_pins" / "v1" / "verification.json"
        ).read_text(encoding="utf-8")
    )
    return {
        "shopnova": shopnova,
        "erpnext": erpnext,
        "frappe": pin_as_snapshot_manifest(frappe),
    }


def bind_recorded_indexes(
    *,
    eval_root: Path = EVAL_ROOT,
    graphify_run: Path = GRAPHIFY_RUN,
    extracted_shopnova: Path = SNAPSHOT_EXTRACT,
) -> dict[str, Any]:
    """Bind available Graphify indexes and mark unverifiable artifacts.

    Args:
        eval_root (Path): Evaluation root.
        graphify_run (Path): Gitignored Graphify run directory.
        extracted_shopnova (Path): Extracted ShopNova snapshot tree.

    Returns:
        dict[str, Any]: Sanitized binding inventory.
    """
    manifests = _load_bindings_inputs(eval_root)
    records: list[dict[str, Any]] = []
    for index_id, repo, backend, model in HISTORICAL_INDEXES:
        graph_dir = graphify_run / index_id
        try:
            record = bind_graphify_index(
                index_id=index_id,
                graph_dir=graph_dir,
                snapshot_manifest=manifests[repo],
                source_root=DEFAULT_ROOTS[repo],
                graphify_version=GRAPHIFY_VERSION,
                extraction_config={"historical_index": True},
                extraction_model=model,
                extraction_backend=backend,
                historical=True,
            )
        except GraphifyBindingError as exc:
            record = {
                "index_id": index_id,
                "source_snapshot_id": manifests[repo]["snapshot_id"],
                "status": "historical_unverified",
                "historical": True,
                "historical_run_contents_proven": False,
                "reason": str(exc),
            }
        records.append(record)
    rebuilt_dir = graphify_run / "shopnova_snapshot_v1_codeonly"
    source_root = extracted_shopnova if extracted_shopnova.is_dir() else DEFAULT_ROOTS["shopnova"]
    rebuilt = bind_graphify_index(
        index_id="shopnova_snapshot_v1_codeonly",
        graph_dir=rebuilt_dir,
        snapshot_manifest=manifests["shopnova"],
        source_root=source_root,
        graphify_version=GRAPHIFY_VERSION,
        extraction_config={"code_only": True, "source": "extracted_snapshot"},
        extraction_backend="local_ast",
        historical=False,
    )
    records.append(rebuilt)
    for index_id in UNBINDABLE_INDEXES:
        records.append(
            {
                "index_id": index_id,
                "status": "historical_unverified",
                "historical": True,
                "historical_run_contents_proven": False,
                "reason": "graph artifact or source manifest is missing or not a source index",
            }
        )
    payload = {
        "schema_version": "kernector.eval.graphify_index_bindings.v1",
        "graphify_version": GRAPHIFY_VERSION,
        "shopnova_snapshot_id": manifests["shopnova"]["snapshot_id"],
        "shopnova_content_tree_sha256": manifests["shopnova"]["content_tree_sha256"],
        "erpnext_snapshot_id": manifests["erpnext"]["snapshot_id"],
        "frappe_pin_id": manifests["frappe"]["snapshot_id"],
        "historical_run_contents_proven": False,
        "note": (
            "Matching current bytes does not prove historical A-H2 source contents. "
            "Historical indexes remain unverified against those runs."
        ),
        "indexes": records,
    }
    encoded = json.dumps(payload)
    if "/Users/" in encoded:
        raise GraphifyBindingError("graphify binding inventory contains an absolute home path")
    dest = (
        eval_root
        / "datasets"
        / "shopnova"
        / "source_snapshots"
        / "v1"
        / "graphify_bindings.json"
    )
    dest.write_text(dump_json(payload), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    """Write Graphify snapshot bindings.

    Args:
        argv (list[str] | None): Optional CLI arguments.

    Returns:
        int: Process status code.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-root", type=Path, default=EVAL_ROOT)
    args = parser.parse_args(argv)
    payload = bind_recorded_indexes(eval_root=args.eval_root)
    print(json.dumps({"index_count": len(payload["indexes"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
