"""Seam 5: standalone self-contained comparative dashboard."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
HTML_NAME = "comparative_dashboard.html"

REQUIRED_SECTIONS = (
    "Executive summary and latest execution status",
    "Complete configuration comparison",
    "Dataset comparison",
    "Graphify standalone evaluation",
    "Graphify incremental value",
    "Graphify root-cause analysis",
    "oasdiff standalone evaluation",
    "OpenAPI normalization results",
    "oasdiff classification results",
    "oasdiff incremental value",
    "Combined Graphify and oasdiff evaluation",
    "Citation grounding improvements",
    "Before-versus-after comparison",
    "Scenario-level results",
    "Precision, Recall, F1 and confidence intervals",
    "Latency, cost and resource consumption",
    "Competitor comparison F1–F13",
    "SaaS and Open Source implications",
    "Architecture decisions",
    "Remaining blockers and acceptance status",
    "Kernector — Baseline RAG",
    "Graphify truncation analysis",
    "Citation-grounding diagnostics",
    "oasdiff root-cause analysis",
    "D/E/H1/H2 comparison",
    "Combined integration value",
    "Competitor capability heatmap",
    "What Are We Comparing?",
)

# Server-rendered body markers must appear without relying on JavaScript.
STATIC_BODY_MARKERS = (
    'id="body-sec-exec"',
    'id="body-sec-config"',
    'id="body-sec-graphify"',
    'id="body-sec-cite"',
    'id="body-sec-graphify-rca"',
    'id="body-sec-oasdiff"',
    "Architecture decision: IMPROVE.",
    "Architecture decision: REASSESS.",
    'id="body-sec-blockers"',
    "Overall decision: INCONCLUSIVE",
    "query_truncated_cases=",
    "sole self-citation rejected",
    "sole_target_a_replay_same_validator",
    "sole_target_b_replay_same_validator",
    "sole_target_c_replay_same_validator",
    "runtime_not_dataset",
    "Static HTML (readable with JavaScript disabled)",
)

RESOURCE_LOAD_RE = re.compile(
    r"""(?ix)
    <script[^>]+src\s*=
    | <link[^>]+href\s*=
    | @import\s+
    | url\(\s*['"]?https?://
    | fonts\.googleapis
    | fonts\.gstatic
    | cdn\.
    | fetch\s*\(
    | XMLHttpRequest
    | navigator\.sendBeacon
    """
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


def _embedded_data(html: str) -> dict:
    match = re.search(r"const DATA = (\{.*?\});\n", html, flags=re.S)
    assert match, "dashboard must embed const DATA"
    return json.loads(match.group(1).replace("<\\/", "</"))


def test_dashboard_is_standalone_when_copied_into_empty_directory(tmp_path: Path) -> None:
    _run_generator()
    src = OUT / HTML_NAME
    dest_dir = tmp_path / "empty"
    dest_dir.mkdir()
    shutil.copy(src, dest_dir / HTML_NAME)
    copied = dest_dir / HTML_NAME
    assert list(dest_dir.iterdir()) == [copied]
    html = copied.read_text(encoding="utf-8")
    assert "<style>" in html
    assert "const DATA =" in html
    assert "<script>" in html
    for section in REQUIRED_SECTIONS:
        assert section in html
    data = _embedded_data(html)
    assert data["sections"]
    assert "N/A" in html or data.get("missing_measurement_label") == "N/A"


def test_dashboard_has_no_external_resource_dependencies() -> None:
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    assert RESOURCE_LOAD_RE.search(html) is None
    assert "http://" not in html.replace("https://", "")
    # Cited evidence URLs may appear as data; they must not be loaded as assets.
    assert "<script src" not in html.lower()
    assert 'rel="stylesheet"' not in html.lower()


def test_dashboard_embedded_data_matches_generated_json_reports() -> None:
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    data = _embedded_data(html)
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    manifest = json.loads(
        (OUT / "results" / "benchmark_manifest.json").read_text(encoding="utf-8")
    )
    assert data["configuration_comparison"]["configurations"]["A"]["precision"] is None
    assert data["configuration_comparison"] == comparison
    assert data["statistical_analysis"] == stats
    assert data["manifest"]["shopnova"]["corpus_sha256"] == manifest["shopnova"]["corpus_sha256"]
    private = data["manifest"]["private_corpus"]
    assert set(private) == {
        "is_private",
        "corpus_sha256",
        "item_count",
        "integrity_status",
        "acceptance_status",
    }
    assert "source_type_counts" not in html
    assert "measured" in html.lower()
    assert "documented" in html.lower()
    assert "filter" in html.lower()
    assert "heatmap" in html.lower()
    null_precision = data["configuration_comparison"]["configurations"]["B"]["precision"]
    assert null_precision is None
    assert "N/A" in html


def test_dashboard_sections_are_server_rendered_without_javascript() -> None:
    """Essential content must be in the HTML body, not JS-populated empty panels."""
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    for marker in STATIC_BODY_MARKERS:
        assert marker in html, f"missing static marker: {marker}"
    # Empty panel anti-pattern: body divs must contain content before closing.
    empty_panels = re.findall(
        r'<div id="body-sec-[^"]+"></div>', html
    )
    assert not empty_panels, f"empty JS-only panels: {empty_panels}"
    data = _embedded_data(html)
    assert data.get("executive_summary")
    assert data.get("graphify_truncation_analysis")
    assert data.get("citation_grounding_diagnostics")
    assert data.get("citation_grounding_sole_target_a", {}).get("claim_citation_valid") == 60
    assert data.get("citation_grounding_sole_target_a", {}).get("validator_unchanged") is True
    assert data.get("citation_grounding_sole_target_b", {}).get("claim_citation_valid") == 55
    assert data.get("citation_grounding_sole_target_b", {}).get("query_truncated_cases") == 0
    assert data.get("citation_grounding_sole_target_b", {}).get("validator_unchanged") is True
    assert data.get("citation_grounding_sole_target_c", {}).get("total_impacts") == 0
    assert data.get("citation_grounding_sole_target_c", {}).get("rag_fallback_used_cases") == 0
    assert data.get("citation_grounding_sole_target_c", {}).get("validator_unchanged") is True
    assert data.get("deh_comparison")
    assert "N/A" in html
