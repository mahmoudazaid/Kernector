"""Architecture pins for shared operation progress (ADR 0019 rules a–h)."""

from __future__ import annotations

import ast
from pathlib import Path

from test.architecture.import_scan import (
    find_forbidden_module_prefixes,
    imported_roots,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

PROGRESS_PACKAGES = (
    REPO_ROOT / "domain" / "progress",
    REPO_ROOT / "application" / "progress",
    REPO_ROOT / "infrastructure" / "progress",
    REPO_ROOT / "composition" / "progress",
)

TRANSPORT_ROOTS = frozenset(
    {
        "fastapi",
        "starlette",
        "uvicorn",
        "httpx",
        "aiohttp",
        "requests",
        "presentation",
    }
)

HEADER_LITERAL = "X-Kernector-Operation-Id"
HEADER_READER = (
    REPO_ROOT / "presentation" / "http" / "operation_tracking.py"
).resolve()

TRACK_CALL_ALLOWLIST = frozenset(
    {
        (REPO_ROOT / "presentation" / "http" / "operation_tracking.py").resolve(),
        (REPO_ROOT / "application" / "progress" / "lifecycle.py").resolve(),
    }
)

LIFECYCLE_RUNTIME_REF_ALLOWLIST = frozenset(
    {
        (REPO_ROOT / "application" / "progress" / "lifecycle.py").resolve(),
        (REPO_ROOT / "presentation" / "http" / "operation_tracking.py").resolve(),
        (REPO_ROOT / "composition" / "progress" / "__init__.py").resolve(),
        (REPO_ROOT / "presentation" / "http" / "deps.py").resolve(),
    }
)

RESTRICTED_LIFECYCLE_RUNTIME_NAMES = frozenset(
    {
        "OperationLifecycle",
        "TrackedOperation",
        "ProgressRuntime",
        "build_progress_runtime",
        "get_progress_runtime",
    }
)

PIPELINE_MODULES = (
    REPO_ROOT / "application" / "sync_connector.py",
    REPO_ROOT / "application" / "ingest_knowledge.py",
    REPO_ROOT / "application" / "manage_documents.py",
    REPO_ROOT / "application" / "ask_general.py",
    REPO_ROOT / "application" / "ask_knowledge.py",
    REPO_ROOT / "application" / "decide_tool_approval.py",
    REPO_ROOT / "composition" / "chat" / "tool_augmented_ask.py",
    REPO_ROOT / "composition" / "software_delivery" / "agent.py",
)

PIPELINE_REPORTING_NAMES = frozenset(
    {"report_stage", "mark_cancelled", "mark_awaiting_input"}
)

PROGRESS_PREFIXES = frozenset(
    {
        "domain.progress",
        "application.progress",
        "infrastructure.progress",
        "composition.progress",
    }
)

STORE_CONTRACT = (
    REPO_ROOT / "test" / "infrastructure" / "progress" / "store_contract.py"
)
COMPOSITION_PROGRESS = REPO_ROOT / "composition" / "progress" / "__init__.py"
READ_POLICY_MODULE = REPO_ROOT / "application" / "progress" / "read.py"

TRACKED_ROUTE_MODULES = (
    REPO_ROOT / "presentation" / "http" / "routes" / "github.py",
    REPO_ROOT / "presentation" / "http" / "routes" / "google_drive.py",
    REPO_ROOT / "presentation" / "http" / "routes" / "jira.py",
    REPO_ROOT / "presentation" / "http" / "routes" / "documents.py",
    REPO_ROOT / "presentation" / "http" / "routes" / "chat.py",
)


def _py_modules(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if path.is_file())


def _string_constants(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[-1])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                names.add(alias.asname or alias.name)
    return names


def _attr_chain(node: ast.AST) -> list[str] | None:
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        parts.reverse()
        return parts
    return None


def _calls_named(path: Path, *, method: str) -> list[ast.Call]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        chain = _attr_chain(node.func)
        if chain and chain[-1] == method:
            hits.append(node)
        elif isinstance(node.func, ast.Name) and node.func.id == method:
            hits.append(node)
    return hits


def _production_modules() -> list[Path]:
    roots = (
        "domain",
        "application",
        "infrastructure",
        "composition",
        "presentation",
        "packs",
    )
    return [
        module
        for root in roots
        for module in _py_modules(REPO_ROOT / root)
    ]


# --- Rule a -----------------------------------------------------------------


def test_rule_a_progress_packages_import_no_transport() -> None:
    offenders: dict[str, list[str]] = {}
    for package in PROGRESS_PACKAGES:
        for path in _py_modules(package):
            hits = sorted(imported_roots(path) & TRANSPORT_ROOTS)
            if hits:
                offenders[path.relative_to(REPO_ROOT).as_posix()] = hits
    assert offenders == {}


def test_rule_a_progress_packages_do_not_embed_header_name() -> None:
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for package in PROGRESS_PACKAGES
        for path in _py_modules(package)
        if HEADER_LITERAL in _string_constants(path)
    ]
    assert offenders == []


def test_rule_a_helper_flags_transport_import(tmp_path: Path) -> None:
    leaky = tmp_path / "leaky.py"
    leaky.write_text("import fastapi\n", encoding="utf-8")
    assert "fastapi" in imported_roots(leaky)


# --- Rule b -----------------------------------------------------------------


def test_rule_b_only_operation_tracking_reads_header() -> None:
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in _production_modules()
        if path.resolve() != HEADER_READER
        and HEADER_LITERAL in _string_constants(path)
    ]
    assert offenders == []


def test_rule_b_operation_tracking_declares_header() -> None:
    assert HEADER_LITERAL in _string_constants(HEADER_READER)


# --- Rule c -----------------------------------------------------------------


def _imports_restricted_lifecycle_runtime_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[-1]
                if root in RESTRICTED_LIFECYCLE_RUNTIME_NAMES:
                    names.add(root)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in RESTRICTED_LIFECYCLE_RUNTIME_NAMES:
                    names.add(alias.name)
    return names


def _references_restricted_lifecycle_runtime_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id in RESTRICTED_LIFECYCLE_RUNTIME_NAMES
    }


def _calls_lifecycle_track(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute) or node.func.attr != "track":
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Name) and receiver.id in {
            "lifecycle",
            "OperationLifecycle",
        }:
            return True
        if any(
            isinstance(sub, ast.Attribute) and sub.attr == "lifecycle"
            for sub in ast.walk(receiver)
        ):
            return True
    return False


def test_rule_c_only_allowlisted_modules_call_lifecycle_track() -> None:
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in _production_modules()
        if path.resolve() not in TRACK_CALL_ALLOWLIST and _calls_lifecycle_track(path)
    ]
    assert offenders == []


def test_rule_c_only_allowlisted_modules_import_lifecycle_runtime() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _production_modules():
        if path.resolve() in LIFECYCLE_RUNTIME_REF_ALLOWLIST:
            continue
        hits = sorted(
            _imports_restricted_lifecycle_runtime_names(path)
            | _references_restricted_lifecycle_runtime_names(path)
        )
        if hits:
            offenders[path.relative_to(REPO_ROOT).as_posix()] = hits
    assert offenders == {}


def test_rule_c_operation_tracking_enters_lifecycle_track() -> None:
    source = HEADER_READER.read_text(encoding="utf-8")
    assert "lifecycle.track(" in source


def test_rule_c_flags_progress_runtime_lifecycle_track(tmp_path: Path) -> None:
    probe = tmp_path / "zz_probe.py"
    probe.write_text(
        "from presentation.http.deps import get_progress_runtime\n"
        "\n"
        "def run(owner, op_id):\n"
        "    with get_progress_runtime().lifecycle.track("
        "owner, kind=\"connector_sync\", operation_id=op_id):\n"
        "        return True\n"
        "\n"
        "def run2(runtime, owner, op_id):\n"
        "    with runtime.lifecycle.track("
        "owner, kind=\"connector_sync\", operation_id=op_id):\n"
        "        return True\n",
        encoding="utf-8",
    )
    assert _calls_lifecycle_track(probe)
    assert "get_progress_runtime" in _imports_restricted_lifecycle_runtime_names(probe)


# --- Rule d -----------------------------------------------------------------


def test_rule_d_pipelines_use_only_reporting_helpers() -> None:
    offenders: dict[str, list[str]] = {}
    for path in PIPELINE_MODULES:
        names = _imported_names(path)
        bad = sorted(
            name
            for name in (
                "OperationLifecycle",
                "track",
                "GetOperationProgress",
                "InMemoryOperationProgressStore",
            )
            if name in names
        )
        if bad:
            offenders[path.relative_to(REPO_ROOT).as_posix()] = bad
            continue
        reporting = names & PIPELINE_REPORTING_NAMES
        if not reporting:
            offenders[path.relative_to(REPO_ROOT).as_posix()] = ["missing_reporting_import"]
    assert offenders == {}


def test_rule_d_pipelines_never_call_track() -> None:
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in PIPELINE_MODULES
        if _calls_named(path, method="track")
    ]
    assert offenders == []


# --- Rule e -----------------------------------------------------------------


def test_rule_e_infrastructure_outside_progress_imports_no_progress() -> None:
    infra_root = (REPO_ROOT / "infrastructure").resolve()
    progress_adapters = (REPO_ROOT / "infrastructure" / "progress").resolve()
    offenders: dict[str, list[str]] = {}
    for path in _py_modules(REPO_ROOT / "infrastructure"):
        if path.resolve().is_relative_to(progress_adapters):
            continue
        hits = sorted(find_forbidden_module_prefixes(path, PROGRESS_PREFIXES))
        if hits:
            offenders[path.relative_to(REPO_ROOT).as_posix()] = hits
    assert offenders == {}
    assert infra_root.is_dir()


def test_rule_e_packs_import_no_progress() -> None:
    offenders = {
        path.relative_to(REPO_ROOT).as_posix(): sorted(
            find_forbidden_module_prefixes(path, PROGRESS_PREFIXES)
        )
        for path in _py_modules(REPO_ROOT / "packs")
        if find_forbidden_module_prefixes(path, PROGRESS_PREFIXES)
    }
    assert offenders == {}


def test_rule_e_progress_adapters_live_only_under_infrastructure_progress() -> None:
    """Store implementations must not appear as infrastructure siblings."""
    infra = REPO_ROOT / "infrastructure"
    strangers = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in infra.rglob("*store*.py")
        if path.is_file()
        and "progress" in path.read_text(encoding="utf-8").casefold()
        and not path.resolve().is_relative_to(
            (REPO_ROOT / "infrastructure" / "progress").resolve()
        )
        and "OperationProgressStore" in path.read_text(encoding="utf-8")
    )
    assert strangers == []


# --- Rule f -----------------------------------------------------------------


def test_rule_f_store_contract_suite_exists() -> None:
    assert STORE_CONTRACT.is_file()
    source = STORE_CONTRACT.read_text(encoding="utf-8")
    assert "OperationProgressStore" in source
    assert "create_if_absent" in source


def test_rule_f_composition_wires_exactly_one_production_store() -> None:
    tree = ast.parse(
        COMPOSITION_PROGRESS.read_text(encoding="utf-8"),
        filename=str(COMPOSITION_PROGRESS),
    )
    store_ctors = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id.endswith("OperationProgressStore")
    ]
    assert len(store_ctors) == 1
    assert store_ctors[0].func.id == "InMemoryOperationProgressStore"
    source = COMPOSITION_PROGRESS.read_text(encoding="utf-8")
    assert source.count("InMemoryOperationProgressStore(") == 1


# --- Rule g -----------------------------------------------------------------


def test_rule_g_http_reads_only_via_get_operation_progress() -> None:
    routes = REPO_ROOT / "presentation" / "http" / "routes" / "operations.py"
    source = routes.read_text(encoding="utf-8")
    assert "reader.execute(" in source
    assert "store.get(" not in source
    assert "OperationProgressStore" not in _imported_names(routes)


def test_rule_g_only_composition_selects_read_policies() -> None:
    offenders: list[str] = []
    for path in _production_modules():
        if path.resolve() == COMPOSITION_PROGRESS.resolve():
            continue
        if path.resolve() == READ_POLICY_MODULE.resolve():
            continue
        if "CreatorOnlyReadPolicy" in _imported_names(path) and _calls_named(
            path, method="CreatorOnlyReadPolicy"
        ):
            offenders.append(path.relative_to(REPO_ROOT).as_posix())
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id.endswith("ReadPolicy")
            ):
                offenders.append(path.relative_to(REPO_ROOT).as_posix())
                break
    assert offenders == []
    assert "CreatorOnlyReadPolicy()" in COMPOSITION_PROGRESS.read_text(encoding="utf-8")


# --- Rule h -----------------------------------------------------------------


def test_rule_h_tracked_routes_declare_tracking_dep_and_enter_track() -> None:
    missing: dict[str, list[str]] = {}
    for path in TRACKED_ROUTE_MODULES:
        problems: list[str] = []
        names = _imported_names(path)
        if "OperationTrackingDep" not in names:
            problems.append("missing_OperationTrackingDep")
        source = path.read_text(encoding="utf-8")
        if "tracking.track(" not in source and "tracking.track (" not in source:
            problems.append("missing_tracking.track_call")
        if problems:
            missing[path.relative_to(REPO_ROOT).as_posix()] = problems
    assert missing == {}


def test_rule_h_operation_tracking_exposes_header_for_openapi() -> None:
    tree = ast.parse(
        HEADER_READER.read_text(encoding="utf-8"),
        filename=str(HEADER_READER),
    )
    header_aliases: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "Header":
            for keyword in node.keywords:
                if keyword.arg == "alias" and isinstance(keyword.value, ast.Name):
                    header_aliases.add(keyword.value.id)
                elif keyword.arg == "alias" and isinstance(
                    keyword.value, ast.Constant
                ):
                    header_aliases.add(str(keyword.value.value))
    assert "OPERATION_ID_HEADER" in header_aliases or HEADER_LITERAL in header_aliases


def test_rule_h_helper_flags_header_only_route_without_track(tmp_path: Path) -> None:
    route = tmp_path / "route.py"
    route.write_text(
        "from presentation.http.operation_tracking import OperationTrackingDep\n"
        "def sync(tracking: OperationTrackingDep):\n"
        "    return True\n",
        encoding="utf-8",
    )
    assert "OperationTrackingDep" in _imported_names(route)
    assert "tracking.track(" not in route.read_text(encoding="utf-8")
