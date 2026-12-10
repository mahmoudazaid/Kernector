"""Env templates must not contain real-looking secrets."""

from __future__ import annotations

import re
from pathlib import Path

POC = Path(__file__).resolve().parents[1]
SECRETISH = re.compile(
    r"(sk-[a-zA-Z0-9]{10,}|pk-lf-[a-zA-Z0-9]{10,}|sk-lf-[a-zA-Z0-9]{10,})"
)


def test_env_example_uses_placeholders_only() -> None:
    text = (POC / ".env.example").read_text(encoding="utf-8")
    assert "YOUR_" in text or "replace" in text.lower() or "placeholder" in text.lower()
    assert SECRETISH.search(text) is None
