"""Seam 5: standalone self-contained comparative dashboard."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
HTML_NAME = "comparative_dashboard.html"

REQUIRED_SECTIONS = (
    'id="exec"',
    'id="objectives"',
    'id="datasets"',
    'id="configs"',
    'id="graphify"',
    'id="oasdiff"',
    'id="competitors"',
    'id="objvs"',
    'id="diff"',
    'id="arch"',
    'id="roadmap"',
    'id="accept"',
    "INCONCLUSIVE",
    "F14",
)

STATIC_BODY_MARKERS = (
    'id="exec"',
    'id="configs"',
    'id="graphify"',
    'id="oasdiff"',
    'id="accept"',
    "Not acceptance-grade",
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


def test_dashboard_is_standalone_when_copied_into_empty_directory(tmp_path: Path) -> None:
    src = OUT / HTML_NAME
    dest_dir = tmp_path / "empty"
    dest_dir.mkdir()
    shutil.copy(src, dest_dir / HTML_NAME)
    copied = dest_dir / HTML_NAME
    assert list(dest_dir.iterdir()) == [copied]
    html = copied.read_text(encoding="utf-8")
    assert "<style>" in html
    assert "<script>" in html
    for section in REQUIRED_SECTIONS:
        assert section in html
    assert "N/A" in html


def test_dashboard_has_no_external_resource_dependencies() -> None:
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    assert RESOURCE_LOAD_RE.search(html) is None
    assert "<script src" not in html.lower()
    assert 'rel="stylesheet"' not in html.lower()


def test_dashboard_keeps_allowlisted_private_metadata() -> None:
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    assert "is_private=true" in html
    assert "item_count allowlisted" in html
    assert "source_type_counts" not in html
    assert "/Users/" not in html


def test_dashboard_sections_are_server_rendered_without_javascript() -> None:
    """Essential content must be in the HTML body, not JS-populated empty panels."""
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    for marker in STATIC_BODY_MARKERS:
        assert marker in html, f"missing static marker: {marker}"
    empty_panels = re.findall(r'<div id="body-sec-[^"]+"></div>', html)
    assert not empty_panels, f"empty JS-only panels: {empty_panels}"
    assert "<noscript>" in html
    assert "INCONCLUSIVE" in html
