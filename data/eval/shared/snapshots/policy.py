"""Inclusion and exclusion policy for evaluation source snapshots."""

from __future__ import annotations

from pathlib import PurePosixPath

INCLUDE_SUFFIXES = frozenset(
    {
        ".py",
        ".js",
        ".mjs",
        ".ts",
        ".tsx",
        ".vue",
        ".json",
        ".css",
        ".html",
        ".txt",
        ".toml",
        ".md",
        ".csv",
        ".yml",
        ".yaml",
        ".sh",
    }
)

INCLUDE_FILENAMES = frozenset(
    {
        "pyproject.toml",
        "modules.txt",
        "patches.txt",
        "hooks.py",
        "setup.py",
        "license",
        "license.txt",
        "manifest.in",
    }
)

EXCLUDE_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        ".eggs",
        "graphify-out",
        ".graphify",
        "coverage",
        "htmlcov",
        ".idea",
        ".vscode",
    }
)

EXCLUDE_FILE_NAMES = frozenset(
    {
        ".ds_store",
        ".env",
        "site_config.json",
        "common_site_config.json",
        "credentials.json",
        "secrets.json",
    }
)

EXCLUDE_SUFFIXES = frozenset(
    {
        ".pyc",
        ".pyo",
        ".so",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".lock",
        ".mp3",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".zip",
        ".tar",
        ".gz",
    }
)

SECRET_NAME_MARKERS = (
    ".env",
    "credential",
    "secret",
    "password",
    "private_key",
    "id_rsa",
)

GENERATED_PATH_MARKERS = (
    "/public/dist/",
    "/banking/assets/",
    "graphify-out/",
)

POLICY_ID = "kernector.eval.source_snapshot.policy.v1"


def posix_relative(path: str) -> str:
    """Normalize a relative path to POSIX form.

    Args:
        path (str): Relative path.

    Returns:
        str: POSIX relative path without a leading ``./``.
    """
    text = str(PurePosixPath(path.replace("\\", "/")))
    while text.startswith("./"):
        text = text[2:]
    return text


def is_generated_result_json(relative_path: str) -> bool:
    """Return True for generated Playwright or capture-result JSON files.

    Args:
        relative_path (str): Snapshot-relative path.

    Returns:
        bool: True when the file is a generated result artifact.
    """
    name = PurePosixPath(posix_relative(relative_path)).name.lower()
    return name.startswith("_") and name.endswith(".json")


def should_exclude_dir(name: str) -> bool:
    """Return True when a directory must not be walked.

    Args:
        name (str): Directory basename.

    Returns:
        bool: True when excluded.
    """
    lowered = name.lower()
    return lowered in EXCLUDE_DIR_NAMES or lowered.endswith(".egg-info")


def exclusion_reason(relative_path: str) -> str | None:
    """Return why a relative path is excluded, or None when it may be included.

    Args:
        relative_path (str): Snapshot-relative path.

    Returns:
        str | None: Exclusion reason, or None when the path is eligible.
    """
    relative = posix_relative(relative_path)
    parts = PurePosixPath(relative).parts
    if any(should_exclude_dir(part) for part in parts[:-1]):
        return "excluded_directory"
    name = parts[-1] if parts else ""
    lowered = name.lower()
    if lowered in EXCLUDE_FILE_NAMES:
        return "excluded_filename"
    if any(marker in lowered for marker in SECRET_NAME_MARKERS):
        return "secret_or_credential"
    suffix = PurePosixPath(lowered).suffix
    if suffix in EXCLUDE_SUFFIXES:
        return "excluded_suffix"
    padded = f"/{relative}/"
    if any(marker in padded or relative.startswith(marker.lstrip("/")) for marker in GENERATED_PATH_MARKERS):
        return "generated_build_artifact"
    if is_generated_result_json(relative):
        return "generated_result_artifact"
    return None


def should_include_file(relative_path: str) -> bool:
    """Return True when a file belongs in the source snapshot.

    Args:
        relative_path (str): Snapshot-relative path.

    Returns:
        bool: True when included.
    """
    if exclusion_reason(relative_path) is not None:
        return False
    name = PurePosixPath(posix_relative(relative_path)).name.lower()
    suffix = PurePosixPath(name).suffix
    return suffix in INCLUDE_SUFFIXES or name in INCLUDE_FILENAMES


def policy_record() -> dict[str, object]:
    """Return the sanitized inclusion and exclusion policy.

    Returns:
        dict[str, object]: Policy document stored on snapshot manifests.
    """
    return {
        "policy_id": POLICY_ID,
        "include_suffixes": sorted(INCLUDE_SUFFIXES),
        "include_filenames": sorted(INCLUDE_FILENAMES),
        "exclude_directories": sorted(EXCLUDE_DIR_NAMES),
        "exclude_filenames": sorted(EXCLUDE_FILE_NAMES),
        "exclude_suffixes": sorted(EXCLUDE_SUFFIXES),
        "exclude_generated_result_json": True,
        "exclude_secrets": True,
        "include_untracked_application_source": True,
        "include_working_tree_modifications": True,
    }
