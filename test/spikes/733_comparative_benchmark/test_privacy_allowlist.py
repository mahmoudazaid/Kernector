"""Seam 2: committed #733 artifacts use only the private-metadata allowlist."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

ALLOWLIST = (
    "is_private",
    "corpus_sha256",
    "item_count",
    "integrity_status",
    "acceptance_status",
)
DENYLIST = (
    "source_type_counts",
    "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT",
    "oie-orange-v1",
    "DatasetFingerprint",
    "relationship_type_counts",
)


def _run_generator() -> None:
    proc = subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_private_corpus_fields_are_allowlisted_only() -> None:
    _run_generator()
    manifest = json.loads(
        (OUT / "results" / "benchmark_manifest.json").read_text(encoding="utf-8")
    )
    private = manifest["private_corpus"]
    assert set(private) == set(ALLOWLIST)
    assert private["is_private"] is True
    assert private["integrity_status"] == "corpus_hash_drift_awaiting_reapproval"
    assert private["acceptance_status"] == "INCONCLUSIVE"
    assert private["item_count"] == 589
    assert private["corpus_sha256"] == (
        "74b31fcd10ad723a7eb8165c3b945f32dd266fe1ae9187ebe3caf41b39ef4d58"
    )


def test_generated_artifacts_omit_private_denylist_and_paths() -> None:
    _run_generator()
    offenders: list[str] = []
    text_suffixes = {".json", ".md", ".html", ".txt", ".csv", ".svg"}
    history_734 = OUT / "history" / "734"
    for path in sorted(OUT.rglob("*")):
        if not path.is_file():
            continue
        if path.is_relative_to(history_734):
            # Historical #734 evidence is preserved as originally written.
            continue
        if path.suffix.lower() not in text_suffixes:
            # Screenshots and other binaries are not UTF-8 text.
            continue
        text = path.read_text(encoding="utf-8")
        for token in DENYLIST:
            if token in text:
                offenders.append(f"{path.name}: {token}")
        if "/Users/" in text or "data/eval/private/" in text:
            offenders.append(f"{path.name}: private path")
    assert offenders == []
