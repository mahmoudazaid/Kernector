"""#599 consumers must resolve ShopNova via the shared dataset (#734)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SPIKE = REPO_ROOT / "data" / "eval" / "spikes" / "599"
DATASET_REF = SPIKE / "dataset_ref.json"
SHN_RE = re.compile(r"SHN-\d+")
EXPECTED_OBSERVED = (
    "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
)
DRIFT_STATUS = "corpus_hash_drift_awaiting_reapproval"
REMOVED_DUPES = (
    "corpus.json",
    "attachment_manifest.json",
    "domain_glossary.json",
    "shopnova_users.json",
)


def _load_ref() -> dict:
    assert DATASET_REF.is_file(), "missing dataset_ref.json"
    return json.loads(DATASET_REF.read_text(encoding="utf-8"))


def _shared_root(ref: dict) -> Path:
    rel = ref["shared_dataset_path"]
    root = REPO_ROOT / rel
    assert root.is_dir(), f"shared dataset missing: {rel}"
    return root


def test_dataset_ref_points_at_shopnova_v1() -> None:
    ref = _load_ref()
    assert ref["shared_dataset_id"] == "kernector.datasets.shopnova.v1"
    assert ref["shared_dataset_path"] == "data/eval/datasets/shopnova/v1"
    assert ref["integrity_status"] == DRIFT_STATUS
    assert ref["observed_corpus_sha256"] == EXPECTED_OBSERVED


def test_shared_corpus_hash_matches_ref_and_meta() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    corpus_path = root / "corpus.json"
    meta = json.loads((root / "dataset_meta.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    assert sha == EXPECTED_OBSERVED
    assert sha == ref["observed_corpus_sha256"]
    assert sha == meta["corpus_sha256"]
    assert meta["integrity_status"] == DRIFT_STATUS
    assert len(json.loads(corpus_path.read_text(encoding="utf-8"))) == 589


def test_spike_no_longer_duplicates_shared_dataset() -> None:
    for name in REMOVED_DUPES:
        assert not (SPIKE / name).exists(), f"duplicate dataset file remains: {name}"
    assert not (SPIKE / "attachments").exists(), "duplicate attachments/ remains"


def test_599_case_source_ids_resolve_against_shared_corpus() -> None:
    ref = _load_ref()
    corpus = json.loads((_shared_root(ref) / "corpus.json").read_text(encoding="utf-8"))
    ids = {str(item["source_id"]) for item in corpus if isinstance(item, dict)}

    missing: list[str] = []

    td = json.loads((SPIKE / "test_design_cases.json").read_text(encoding="utf-8"))
    for case in td:
        for sid in case.get("source_ids") or []:
            if sid not in ids:
                missing.append(f"{case.get('case_id')}:{sid}")

    gold = json.loads((SPIKE / "rag_gold_labels.json").read_text(encoding="utf-8"))
    for case in gold:
        for ev in case.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            sid = ev.get("source_id")
            if sid and sid not in ids:
                missing.append(f"{case.get('case_id')}:{sid}")

    rag = json.loads((SPIKE / "rag_cases.json").read_text(encoding="utf-8"))
    for case in rag:
        for sid in SHN_RE.findall(case.get("query") or ""):
            if sid not in ids:
                missing.append(f"{case.get('case_id')}:query:{sid}")

    calib = json.loads(
        (SPIKE / "judge_calibration_cases.json").read_text(encoding="utf-8")
    )
    for case in calib if isinstance(calib, list) else calib.get("cases", []):
        if not isinstance(case, dict):
            continue
        blob = json.dumps(case)
        for sid in SHN_RE.findall(blob):
            if sid not in ids:
                missing.append(f"calib:{case.get('case_id')}:{sid}")

    assert missing == []


def test_rag_gold_attachment_paths_resolve() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    gold = json.loads((SPIKE / "rag_gold_labels.json").read_text(encoding="utf-8"))
    missing: list[str] = []
    for case in gold:
        for ev in case.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            for key in ("attachment", "path", "attachment_path", "file"):
                rel = ev.get(key)
                if not rel:
                    continue
                if not (root / rel).is_file():
                    missing.append(f"{case.get('case_id')}:{rel}")
    assert missing == []


def test_attachment_manifest_sha256_match_shared_files() -> None:
    ref = _load_ref()
    root = _shared_root(ref)
    manifest = json.loads(
        (root / "attachment_manifest.json").read_text(encoding="utf-8")
    )
    mismatches: list[str] = []
    for att in manifest.get("attachments") or []:
        rel = att.get("path")
        expected = att.get("sha256")
        if not rel or not expected:
            continue
        path = root / rel
        assert path.is_file(), f"missing attachment: {rel}"
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != expected:
            mismatches.append(rel)
    assert mismatches == []


def test_spike_owned_eval_artifacts_preserved() -> None:
    required = (
        "PROTOCOL.md",
        "decision_matrix.json",
        "model_config.json",
        "judge_prompts.json",
        "evaluation_rubrics.json",
        "judge_calibration_cases.json",
        "rag_cases.json",
        "rag_gold_labels.json",
        "test_design_cases.json",
        "test_design_gold_labels.json",
        "routing_cases.json",
        "RESULTS_STATUS.md",
        "dataset_ref.json",
    )
    missing = [name for name in required if not (SPIKE / name).is_file()]
    assert missing == []


def test_no_circular_dependency_on_734_contracts() -> None:
    """#599 regression must not import #734 CIA contract packages."""
    this_dir = Path(__file__).resolve().parent
    offenders: list[str] = []
    # Build forbidden snippets without embedding them as contiguous literals here.
    forbidden = (
        "from " + "contracts",
        "import " + "contracts",
        "data.eval.spikes." + "734",
        "spikes/" + "734/contracts",
    )
    import_line = re.compile(r"^\s*(from|import)\s+contracts(\.|$|\s)", re.M)
    for path in this_dir.rglob("*.py"):
        if path.name == Path(__file__).name:
            # Skip this guard file; it intentionally mentions forbidden tokens.
            continue
        text = path.read_text(encoding="utf-8")
        if import_line.search(text) or any(token in text for token in forbidden):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []
