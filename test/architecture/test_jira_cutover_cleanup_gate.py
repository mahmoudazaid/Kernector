"""#572 cleanup gate: backfill evidence, inventory 1–19, retained vs removal candidates."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Ticket inventory rows → disposition after A–D + this verification.
INVENTORY_ROWS: dict[int, tuple[str, str]] = {
    1: ("composition/jira/cloud.py", "green: Hub edition routing + guard"),
    2: (
        "composition/jira/data_center.py",
        "retained: documented headless/local #346 env/JSON composition",
    ),
    3: (
        "composition/jira/data_center_hub.py",
        "green: Hub path; remove obsolete bound_env_hub_* post-audit",
    ),
    4: ("composition/jira/edition.py", "green: shared Story A resolver"),
    5: ("composition/container.py build_test_design_sources", "green: TD matrix + reroute"),
    6: ("composition/test_design/jira_cloud_source.py", "green: via build_test_design_sources"),
    7: (
        "composition/test_design/jira_data_center_source.py",
        "green: via build_test_design_sources",
    ),
    8: ("composition/test_design/facade.py Xray path", "green: TD/Xray matrix evidence"),
    9: ("composition/xray_export/wiring.py", "green: Xray matrix"),
    10: ("composition/mcp + xray_export/mcp.py", "green: MCP matrix"),
    11: ("composition/project/connectors.py", "green: connectors matrix"),
    12: (
        "composition/software_delivery agent + Xray prepare",
        "remap: inherits composition Xray wiring (#569); no separate env routing",
    ),
    13: ("presentation/http/routes/jira.py + OAuth deps", "green: Hub HTTP + auth cells"),
    14: (
        "require_process_bound_jira_when_data_center",
        "removed: deleted after caller audit (#572 cleanup)",
    ),
    15: ("presentation/http/errors.py", "seam3: normal-setup copy check"),
    16: (
        "infrastructure/config.py",
        "retained: JIRA_DC_* parsers for documented headless/upgrade; ordinary imports pass guard",
    ),
    17: (
        "web/components/documents/JiraPanel.tsx",
        "remap: UI↔API covered by Hub HTTP suites under A; no env routing in web (frontend secrets guard)",
    ),
    18: (
        "Evaluations / live TD paths",
        "remap: inherit workspace sources via build_test_design_sources; isolation offline evidence",
    ),
    19: (
        "packs/software_delivery Xray docs",
        "seam3: normal-setup vs headless carve-out",
    ),
}

RETAINED_PATHS: dict[str, str] = {
    "composition/jira/data_center.py": "documented headless/local Data Center adapter (#346)",
    "composition/jira/backfill_workspace_config.py": "supported oneshot upgrade backfill from env",
    "composition/jira/env_oauth_migration.py": "supported OAuth app migration (#570)",
    "infrastructure/config.py JIRA_DC_* parsers": "headless/upgrade settings load; not product routing",
    "infrastructure/catalog/migrations/026_workspace_jira_configuration.sql": "persisted workspace edition schema",
    "infrastructure/catalog/migrations/027_workspace_jira_backfill_state.sql": "backfill state machine",
}

REMOVED_PATHS: tuple[str, ...] = (
    "presentation/http/deps.py::require_process_bound_jira_when_data_center",
    "composition/jira/data_center_hub.py::bound_env_hub_credential_store",
    "composition/jira/data_center_hub.py::_require_env_hub_instance",
    "composition/jira/data_center.py re-export bound_env_hub_credential_store",
)


def test_inventory_covers_all_nineteen_ticket_rows() -> None:
    assert sorted(INVENTORY_ROWS) == list(range(1, 20))
    for row, (surface, disposition) in INVENTORY_ROWS.items():
        assert surface.strip(), f"row {row} missing surface"
        assert disposition.strip(), f"row {row} missing disposition"


def test_backfill_migration_and_offline_evidence_exist() -> None:
    migration_026 = (
        REPO_ROOT
        / "infrastructure"
        / "catalog"
        / "migrations"
        / "026_workspace_jira_configuration.sql"
    )
    migration_027 = (
        REPO_ROOT
        / "infrastructure"
        / "catalog"
        / "migrations"
        / "027_workspace_jira_backfill_state.sql"
    )
    backfill_composition = REPO_ROOT / "composition" / "jira" / "backfill_workspace_config.py"
    backfill_tests = (
        REPO_ROOT / "test" / "composition" / "jira" / "test_backfill_workspace_config.py",
        REPO_ROOT / "test" / "application" / "jira" / "test_backfill_workspace_config.py",
        REPO_ROOT / "test" / "infrastructure" / "connectors" / "jira" / "test_sql_workspace_jira_config.py",
    )
    assert migration_026.is_file()
    assert migration_027.is_file()
    assert backfill_composition.is_file()
    for path in backfill_tests:
        assert path.is_file(), path


def test_removed_env_routing_symbols_absent_from_production_code() -> None:
    """After cleanup: obsolete symbols remain only in tests/guards (forbidden-name lists)."""
    allowed_prefixes = (
        "test/",
    )
    symbols = (
        "bound_env_hub_credential_store",
        "_require_env_hub_instance",
        "require_process_bound_jira_when_data_center",
    )
    offenders: list[str] = []
    scanned = 0
    for path in REPO_ROOT.rglob("*.py"):
        rel_parts = path.relative_to(REPO_ROOT).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        if "/__pycache__/" in f"/{rel}/":
            continue
        if rel.startswith(allowed_prefixes):
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8", errors="ignore")
        for symbol in symbols:
            if symbol in text:
                offenders.append(f"{rel}:{symbol}")
    assert scanned > 0, "cleanup gate scanned no production Python files"
    assert offenders == []


def test_retained_paths_exist() -> None:
    for path_key, reason in RETAINED_PATHS.items():
        assert reason.strip()
        path = path_key.split(" ", 1)[0]
        if path.endswith(".py") or path.endswith(".sql"):
            assert (REPO_ROOT / path).is_file(), path_key
