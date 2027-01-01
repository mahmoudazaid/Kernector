"""Lazy Xray tool importer maps missing Cloud credentials (#769)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import SourceNotConnectedError, SourceReauthorizationRequiredError
from composition.container import _xray_tool_collaborators
from domain.errors import ToolSourceNotConnectedError
from infrastructure.config import DomainToolSettings, XraySettings, load_settings
from packs.software_delivery.tools.xray_target import XrayTargetTool
from test.composition.jira.jira_fakes import (
    ACME,
    DEFAULT_WORKSPACE_ID,
    connection,
    jira_settings,
    seed_workspace_edition,
    stores,
)


def _cloud_settings(tmp_path: Path, **xray: object):
    values = {
        "deployment": "cloud",
        "project_key": "QA",
        "link_type": "Test",
    }
    values.update(xray)
    return replace(
        jira_settings(load_settings(), tmp_path),
        xray=XraySettings(**values),  # type: ignore[arg-type]
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )


def test_missing_cloud_xray_credentials_raise_tool_source_not_connected(
    tmp_path: Path,
) -> None:
    settings = _cloud_settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)
    _, grants = stores(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None

    with pytest.raises(ToolSourceNotConnectedError):
        importer.schema()


def test_xray_target_through_lazy_importer_is_source_not_connected(
    tmp_path: Path,
) -> None:
    settings = _cloud_settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)
    _, grants = stores(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None
    tool = XrayTargetTool(importer=importer, destination_label="QA")

    with pytest.raises(ToolSourceNotConnectedError):
        tool.run({})


def test_reauthorization_required_raises_tool_source_not_connected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _cloud_settings(
        tmp_path,
        client_id="xray-client-id",
        client_secret="xray-client-secret",
        jira_cloud_id=ACME.cloud_id,
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)
    _, grants = stores(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    def _reauth(*_args: object, **_kwargs: object) -> None:
        raise SourceReauthorizationRequiredError("reconnect")

    monkeypatch.setattr(
        "composition.xray_export.destination.authorize_xray_destination",
        _reauth,
    )

    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None

    with pytest.raises(ToolSourceNotConnectedError):
        importer.schema()


def test_unmapped_source_not_connected_is_not_raised_from_lazy_schema(
    tmp_path: Path,
) -> None:
    """Composition must not leak application SourceNotConnectedError to packs."""
    settings = _cloud_settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)
    _, grants = stores(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None

    with pytest.raises(ToolSourceNotConnectedError):
        try:
            importer.schema()
        except SourceNotConnectedError:
            pytest.fail("SourceNotConnectedError must be mapped at composition")
