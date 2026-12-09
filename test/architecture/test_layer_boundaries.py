"""Guards the dependency direction between layers.

`test/domain/test_domain_boundaries.py` covers the innermost layer. This file
covers the outward layers, so the arrows in ARCHITECTURE.md cannot quietly
reverse:

    presentation ──> composition ──> application ──> domain
                          └────────> infrastructure ─────┘

Server frameworks (``fastapi`` / ``uvicorn`` / ``starlette``) may live only
under ``presentation/http/**`` and ``presentation/mcp/**``. The ``mcp`` SDK
may live only under ``presentation/mcp/**``. ``httpx`` stays in
``IO_PACKAGES`` as an HTTP *client* library (ADR 0002 §5) — it is not a
server-framework rule. ``test/`` is outside :func:`_modules`, so TestClient
imports of ``httpx`` are fine.
"""

import sys
from pathlib import Path

import pytest

from test.architecture.import_scan import (
    find_forbidden_imports,
    find_forbidden_module_prefixes,
    find_non_allowed_imports,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

# Third-party packages that perform I/O. Only `infrastructure` may reach these.
IO_PACKAGES = {
    "langchain",
    "langchain_anthropic",
    "langchain_core",
    "langchain_google_genai",
    "langchain_openai",
    "langgraph",
    "langsmith",
    "langfuse",
    "openai",
    "anthropic",
    "ollama",
    "chromadb",
    "milvus",
    "pymilvus",
    "sqlalchemy",
    "psycopg",
    "requests",
    "httpx",
    "aiohttp",
    "pypdf",
    "fpdf",
    "numpy",
    "pandas",
    "dotenv",
    "google",
    "googleapiclient",
    "google_genai",
    "httplib2",
}

# FastAPI stack — allowed only under presentation/http/** and presentation/mcp/**.
SERVER_FRAMEWORKS = {"fastapi", "uvicorn", "starlette"}

# Official MCP SDK — allowed only under presentation/mcp/**.
MCP_SDK = {"mcp", "mcp_types"}

LAYER_RULES: dict[str, set[str]] = {
    # Use-case orchestration: domain only. No UI, no I/O, no adapters, no packs.
    "application": {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
        *IO_PACKAGES,
        *SERVER_FRAMEWORKS,
        *MCP_SDK,
    },
    # Implements the ports. Never reaches back into the layers above it.
    "infrastructure": {
        "application",
        "presentation",
        "composition",
        "packs",
        *SERVER_FRAMEWORKS,
        *MCP_SDK,
    },
    # The outermost edge: may wire anything inward, but is not a UI itself.
    "composition": {
        "presentation",
        *SERVER_FRAMEWORKS,
        *MCP_SDK,
    },
    # Presentation adapters (HTTP, CLI, MCP). Must go through composition for I/O.
    # SERVER_FRAMEWORKS / MCP_SDK are applied via :func:`_forbidden_for` with
    # path-prefix exceptions for presentation/http/** and presentation/mcp/**.
    "presentation": {
        "infrastructure",
        "packs",
        *IO_PACKAGES,
    },
    # Optional executable domain packs: domain + stdlib only.
    "packs": {
        "application",
        "infrastructure",
        "presentation",
        "composition",
        *IO_PACKAGES,
        *SERVER_FRAMEWORKS,
        *MCP_SDK,
    },
}


def _modules(layer: str) -> list[Path]:
    return sorted((REPO_ROOT / layer).rglob("*.py"))


def _under_presentation_adapter(module_path: Path, adapter: str) -> bool:
    rel = module_path.resolve().relative_to(REPO_ROOT)
    return (
        len(rel.parts) >= 2
        and rel.parts[0] == "presentation"
        and rel.parts[1] == adapter
    )


def _under_presentation_http(module_path: Path) -> bool:
    return _under_presentation_adapter(module_path, "http")


def _under_presentation_mcp(module_path: Path) -> bool:
    return _under_presentation_adapter(module_path, "mcp")


def _forbidden_for(layer: str, module_path: Path) -> set[str]:
    """Return the denylist for *module_path*, including path-prefix exceptions."""
    forbidden = set(LAYER_RULES[layer])
    if layer != "presentation":
        return forbidden
    if not (
        _under_presentation_http(module_path) or _under_presentation_mcp(module_path)
    ):
        forbidden |= SERVER_FRAMEWORKS
    if not _under_presentation_mcp(module_path):
        forbidden |= MCP_SDK
    return forbidden


CASES = [
    (layer, module)
    for layer in LAYER_RULES
    for module in _modules(layer)
]


@pytest.mark.parametrize("layer", LAYER_RULES)
def test_layer_modules_are_discovered(layer: str) -> None:
    assert _modules(layer), f"no modules found under {layer}/"


@pytest.mark.parametrize(
    "layer,module_path", CASES, ids=[f"{layer}/{m.name}" for layer, m in CASES]
)
def test_layer_imports_no_forbidden_packages(layer: str, module_path: Path) -> None:
    forbidden = find_forbidden_imports(module_path, _forbidden_for(layer, module_path))
    assert not forbidden, (
        f"{module_path.relative_to(REPO_ROOT)} imports {sorted(forbidden)}, "
        f"which {layer}/ may not depend on"
    )


# ARCHITECTURE.md: packs/ may import `domain` and the standard library only.
PACK_ALLOWED_IMPORTS = {*sys.stdlib_module_names, "domain", "packs"}


@pytest.mark.parametrize(
    "module_path", _modules("packs"), ids=lambda m: str(m.relative_to(REPO_ROOT))
)
def test_packs_import_only_domain_and_stdlib(module_path: Path) -> None:
    hits = find_non_allowed_imports(module_path, allowed=PACK_ALLOWED_IMPORTS)
    assert not hits, (
        f"{module_path.relative_to(REPO_ROOT)} imports {sorted(hits)}, "
        "but packs/ may import only domain and the standard library"
    )


@pytest.mark.parametrize("source", ["import pydantic\n", "from yaml import load\n"])
def test_planted_pack_third_party_import_is_detected(
    tmp_path: Path, source: str
) -> None:
    module = tmp_path / "bad_pack.py"
    module.write_text(source, encoding="utf-8")
    assert find_non_allowed_imports(module, allowed=PACK_ALLOWED_IMPORTS)


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import infrastructure\n", {"infrastructure"}),
        ("import packs\n", {"packs"}),
        ("from packs.software_delivery import scoring\n", {"packs"}),
        ("import fastapi\n", {"fastapi"}),
        ("from starlette.responses import JSONResponse\n", {"starlette"}),
        ("import uvicorn\n", {"uvicorn"}),
        ("import google\n", {"google"}),
        ("from googleapiclient.discovery import build\n", {"googleapiclient"}),
        ("import httplib2\n", {"httplib2"}),
    ],
)
def test_planted_application_forbidden_import_is_detected(
    tmp_path: Path, source: str, expected: set[str]
) -> None:
    module = tmp_path / "bad_application.py"
    module.write_text(source, encoding="utf-8")
    assert find_forbidden_imports(module, LAYER_RULES["application"]) == expected


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import application\n", {"application"}),
        ("import infrastructure\n", {"infrastructure"}),
        ("from composition.tools.registry import build_tool_registry\n", {"composition"}),
        ("import fastapi\n", {"fastapi"}),
        ("import google\n", {"google"}),
        ("from googleapiclient.discovery import build\n", {"googleapiclient"}),
        ("import httplib2\n", {"httplib2"}),
    ],
)
def test_planted_pack_forbidden_import_is_detected(
    tmp_path: Path, source: str, expected: set[str]
) -> None:
    module = tmp_path / "bad_pack.py"
    module.write_text(source, encoding="utf-8")
    assert find_forbidden_imports(module, LAYER_RULES["packs"]) == expected


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import fastapi\n", {"fastapi"}),
        ("import uvicorn\n", {"uvicorn"}),
        ("from starlette.middleware.cors import CORSMiddleware\n", {"starlette"}),
        ("import google\n", {"google"}),
        ("from googleapiclient.http import MediaIoBaseDownload\n", {"googleapiclient"}),
        ("import httplib2\n", {"httplib2"}),
    ],
)
def test_planted_non_http_presentation_server_framework_is_detected(
    tmp_path: Path, source: str, expected: set[str]
) -> None:
    """Server frameworks are forbidden outside presentation/http|mcp/**."""
    # Path must sit under presentation/cli so _forbidden_for applies
    # SERVER_FRAMEWORKS (tmp_path never triggers the production helper).
    module = tmp_path / "bad_presentation.py"
    module.write_text(source, encoding="utf-8")
    denylist = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "cli" / "x.py"
    )
    assert find_forbidden_imports(module, denylist) == expected


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import mcp\n", {"mcp"}),
        ("from mcp.server import Server\n", {"mcp"}),
    ],
)
def test_planted_non_mcp_presentation_mcp_sdk_is_detected(
    tmp_path: Path, source: str, expected: set[str]
) -> None:
    """The mcp SDK is forbidden outside presentation/mcp/**."""
    module = tmp_path / "bad_presentation.py"
    module.write_text(source, encoding="utf-8")
    denylist = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "http" / "x.py"
    )
    assert find_forbidden_imports(module, denylist) == expected
    denylist_cli = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "cli" / "x.py"
    )
    assert find_forbidden_imports(module, denylist_cli) == expected


def test_planted_presentation_http_may_import_fastapi(tmp_path: Path) -> None:
    """The path-prefix exception allows FastAPI under presentation/http/**."""
    module = tmp_path / "http_route.py"
    module.write_text("from fastapi import FastAPI\n", encoding="utf-8")
    denylist = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "http" / "x.py"
    )
    assert find_forbidden_imports(module, denylist) == set()
    assert SERVER_FRAMEWORKS.isdisjoint(denylist)


def test_planted_presentation_mcp_may_import_starlette_and_mcp(
    tmp_path: Path,
) -> None:
    """presentation/mcp/** may import server frameworks and the mcp SDK."""
    module = tmp_path / "mcp_app.py"
    module.write_text(
        "from starlette.applications import Starlette\n"
        "from mcp.server import Server\n",
        encoding="utf-8",
    )
    denylist = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "mcp" / "x.py"
    )
    assert find_forbidden_imports(module, denylist) == set()
    assert SERVER_FRAMEWORKS.isdisjoint(denylist)
    assert MCP_SDK.isdisjoint(denylist)


def test_planted_presentation_http_may_not_import_mcp_sdk(tmp_path: Path) -> None:
    """HTTP adapter must not depend on the mcp SDK."""
    module = tmp_path / "http_route.py"
    module.write_text("from mcp.server import Server\n", encoding="utf-8")
    denylist = _forbidden_for(
        "presentation", REPO_ROOT / "presentation" / "http" / "x.py"
    )
    assert find_forbidden_imports(module, denylist) == {"mcp"}


# Build tooling whose job *is* to serialize another adapter's schema, so the
# peer-import rule below cannot apply. Keep this list empty of runtime modules.
PEER_IMPORT_EXEMPT = {Path("presentation/cli/export_openapi.py")}

_PEER_ADAPTERS = ("http", "cli", "mcp")


def test_presentation_adapters_are_mutually_isolated() -> None:
    """Keep each UI replaceable: adapters must not import each other."""
    for adapter in _PEER_ADAPTERS:
        root = REPO_ROOT / "presentation" / adapter
        assert root.is_dir(), f"presentation/{adapter} no longer exists"
        forbidden = {
            f"presentation.{peer}"
            for peer in _PEER_ADAPTERS
            if peer != adapter
        }
        for path in sorted(root.rglob("*.py")):
            if path.relative_to(REPO_ROOT) in PEER_IMPORT_EXEMPT:
                continue
            hits = find_forbidden_module_prefixes(path, forbidden)
            assert not hits, (
                f"{path.relative_to(REPO_ROOT)} imports {sorted(hits)}"
            )


@pytest.mark.parametrize(
    "source_adapter,target",
    [
        ("http", "presentation.cli"),
        ("http", "presentation.mcp"),
        ("cli", "presentation.http"),
        ("cli", "presentation.mcp"),
        ("mcp", "presentation.http"),
        ("mcp", "presentation.cli"),
    ],
)
def test_planted_pairwise_peer_adapter_import_is_detected(
    tmp_path: Path, source_adapter: str, target: str
) -> None:
    """Every peer direction must be caught by the isolation scan."""
    module = _plant_presentation_module(
        tmp_path, source_adapter, f"import {target}\n"
    )
    assert find_forbidden_module_prefixes(module, {target}) == {target}


def test_peer_import_exemptions_all_exist() -> None:
    """A stale exemption would silently widen the isolation rule."""
    for relative in PEER_IMPORT_EXEMPT:
        assert (REPO_ROOT / relative).is_file(), f"{relative} no longer exists"


def _plant_presentation_module(tmp_path: Path, adapter: str, source: str) -> Path:
    """Write *source* into a fake ``presentation/<adapter>`` package.

    ``_package_parts_for`` walks ``__init__.py`` upward, so relative imports
    only resolve inside a real package. Building it under ``tmp_path`` keeps
    the architecture suite from writing into ``REPO_ROOT``.
    """
    package = tmp_path / "presentation" / adapter
    package.mkdir(parents=True)
    (tmp_path / "presentation" / "__init__.py").write_text("", encoding="utf-8")
    (package / "__init__.py").write_text("", encoding="utf-8")
    module = package / "leak.py"
    module.write_text(source, encoding="utf-8")
    return module


@pytest.mark.parametrize(
    "source",
    [
        "import presentation.http\n",
        "from presentation.http import deps\n",
        "from presentation import http\n",
        "from .. import http\n",
        "from ..http import deps\n",
    ],
)
def test_planted_peer_adapter_import_is_detected(tmp_path: Path, source: str) -> None:
    """Every import form that names ``presentation.http`` must be caught."""
    module = _plant_presentation_module(tmp_path, "cli", source)

    hits = find_forbidden_module_prefixes(module, {"presentation.http"})

    assert hits == {"presentation.http"}


def test_planted_relative_import_above_package_root_is_not_resolved(
    tmp_path: Path,
) -> None:
    """A level that escapes the package resolves to nothing, not a bare name."""
    module = _plant_presentation_module(
        tmp_path, "cli", "from ....http import deps\n"
    )

    assert find_forbidden_module_prefixes(module, {"presentation.http"}) == set()
    assert find_forbidden_module_prefixes(module, {"http"}) == set()


def test_composition_and_presentation_do_not_import_test() -> None:
    """Eval and other production wiring must not import test doubles."""
    for layer in ("composition", "presentation"):
        for module_path in _modules(layer):
            hits = find_forbidden_imports(module_path, {"test"})
            assert not hits, (
                f"{module_path.relative_to(REPO_ROOT)} imports test/"
            )


def test_composition_does_not_reexport_raw_load_settings() -> None:
    """Presentation obtains settings only through ``load_runtime_settings``."""
    import composition

    assert not hasattr(composition, "load_settings")
    assert callable(composition.load_runtime_settings)


def test_chat_intent_imports_only_domain_and_stdlib() -> None:
    """Chat-time intent selection is pack vocabulary, so it stays pack-shaped."""
    module_path = REPO_ROOT / "packs/software_delivery/chat_intent.py"

    forbidden = find_forbidden_imports(module_path, LAYER_RULES["packs"])

    assert not forbidden, (
        f"{module_path.relative_to(REPO_ROOT)} imports {sorted(forbidden)}, "
        "which packs/ may not depend on"
    )


def test_markdown_renderer_imports_only_application_and_stdlib() -> None:
    """Shared Markdown renderer stays pure: no packs, I/O, or frameworks."""
    module_path = REPO_ROOT / "application/markdown.py"

    hits = find_non_allowed_imports(
        module_path,
        allowed={"__future__", "application", "collections", "dataclasses"},
        forbidden=LAYER_RULES["application"],
    )

    assert not hits, (
        f"{module_path.relative_to(REPO_ROOT)} imports {sorted(hits)}; "
        "markdown renderer may only use application + stdlib"
    )


def test_software_delivery_test_design_pack_does_not_import_github() -> None:
    """Pack-local test_design must stay provider-neutral (SourceDocument only)."""
    root = REPO_ROOT / "packs" / "software_delivery" / "test_design"
    forbidden = {"infrastructure", "httpx", "composition", "presentation"}
    for module_path in sorted(root.rglob("*.py")):
        hits = find_forbidden_imports(module_path, forbidden)
        assert not hits, (
            f"{module_path.relative_to(REPO_ROOT)} imports {sorted(hits)}"
        )
        text = module_path.read_text(encoding="utf-8")
        assert "connectors.github" not in text
        assert "GitHubIssue" not in text
        assert "HttpGitHubClient" not in text


def test_only_infrastructure_imports_google_drive_client() -> None:
    """The Google Drive SDK must stay behind infrastructure adapters."""
    forbidden = {"google", "googleapiclient", "httplib2"}
    for layer in ("application", "composition", "domain", "packs", "presentation"):
        for module_path in _modules(layer):
            hits = find_forbidden_imports(module_path, forbidden)
            assert not hits, (
                f"{module_path.relative_to(REPO_ROOT)} imports {sorted(hits)}"
            )


def test_drive_sync_cli_reaches_the_connector_only_through_composition() -> None:
    cli = REPO_ROOT / "presentation" / "cli" / "sync_google_drive.py"
    assert not find_forbidden_imports(
        cli, {"infrastructure", "google", "googleapiclient"}
    )
    source = cli.read_text(encoding="utf-8")
    assert "from composition import" in source
    assert "sync_google_drive" in source


def test_github_sync_cli_reaches_the_connector_only_through_composition() -> None:
    cli = REPO_ROOT / "presentation" / "cli" / "sync_github.py"
    assert not find_forbidden_imports(cli, {"infrastructure", "httpx"})
    source = cli.read_text(encoding="utf-8")
    assert "from composition import" in source
    assert "sync_github" in source


def test_github_http_routes_reach_connectors_only_through_composition() -> None:
    routes = REPO_ROOT / "presentation" / "http" / "routes" / "github.py"
    assert not find_forbidden_imports(routes, {"infrastructure", "httpx"})
    source = routes.read_text(encoding="utf-8")
    assert "from composition import" in source


def test_pyproject_does_not_declare_a_github_sdk() -> None:
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    forbidden = ("PyGithub", "githubkit", "gidgethub", "pygithub")
    for name in forbidden:
        assert name not in text, f"unexpected GitHub SDK dependency: {name}"
    assert 'github = [' in text or 'github=[' in text
    assert "httpx" in text


def test_only_infrastructure_reaches_the_jira_adapter() -> None:
    """Domain, application, packs, and presentation never import Jira/Atlassian code."""
    forbidden = {"atlassian", "jira", "infrastructure.connectors.jira"}
    for layer in ("application", "domain", "packs", "presentation"):
        for module_path in _modules(layer):
            hits = find_forbidden_module_prefixes(module_path, forbidden)
            assert not hits, (
                f"{module_path.relative_to(REPO_ROOT)} imports {sorted(hits)}"
            )


def test_planted_jira_adapter_import_in_application_is_detected(tmp_path: Path) -> None:
    planted = tmp_path / "planted.py"
    planted.write_text(
        "from infrastructure.connectors.jira.client import HttpJiraClient\n",
        encoding="utf-8",
    )

    assert find_forbidden_module_prefixes(planted, {"infrastructure.connectors.jira"})


def test_jira_http_routes_reach_connectors_only_through_composition() -> None:
    routes = REPO_ROOT / "presentation" / "http" / "routes" / "jira.py"
    assert not find_forbidden_imports(routes, {"infrastructure", "httpx"})
    assert "from composition import" in routes.read_text(encoding="utf-8")


def test_pyproject_does_not_declare_a_jira_sdk() -> None:
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for name in ("atlassian-python-api", '"jira>', '"jira=', "pycontribs", "jira-python"):
        assert name not in text, f"unexpected Jira SDK dependency: {name}"
    assert "jira = [" in text
