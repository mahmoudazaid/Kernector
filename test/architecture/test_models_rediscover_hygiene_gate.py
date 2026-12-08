"""Scoped hygiene: legacy models/rediscover tokens must be gone (#553).

Unrelated Xray/Drive ``rediscover`` terminology is out of scope and excluded
by scanning only the five rediscover-alias tokens below.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

_TOKENS = (
    "models/rediscover",
    "RediscoverProviderModels",
    "build_rediscover_provider_models",
    "rediscoverProviderModels",
    "rediscoverModels",
)

_SCAN_ROOTS = (
    "application",
    "presentation",
    "composition",
    "infrastructure",
    "domain",
    "docs",
    "web",
)

_SKIP_DIR_NAMES = frozenset(
    {
        ".venv",
        "node_modules",
        "generated",
        "__pycache__",
        ".next",
        "migrations",
        "__tests__",
    }
)

_TEXT_SUFFIXES = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".md",
        ".json",
        ".yml",
        ".yaml",
        ".toml",
    }
)


def test_scoped_hygiene_has_zero_models_rediscover_tokens() -> None:
    hits: list[str] = []
    for root_name in _SCAN_ROOTS:
        root = REPO_ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix not in _TEXT_SUFFIXES:
                continue
            if any(part in _SKIP_DIR_NAMES for part in path.parts):
                continue
            # Unrelated connector rediscovery lives under these trees; skip
            # whole files there so Xray/Drive terminology never trips this gate.
            relative = path.relative_to(REPO_ROOT).as_posix()
            if "/connectors/xray/" in relative or "/connectors/google_drive/" in relative:
                continue
            text = path.read_text(encoding="utf-8")
            for token in _TOKENS:
                if token in text:
                    hits.append(f"{relative}: {token}")
    assert hits == [], (
        "legacy models/rediscover tokens must have zero scoped hits; found:\n"
        + "\n".join(hits)
    )
