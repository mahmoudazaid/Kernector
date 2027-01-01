"""Chat keeps Xray source errors; MCP maps them to source_not_connected (#769)."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from application.errors import SourceNotConnectedError
from composition.container import _xray_tool_collaborators
from composition.jira.data_center_hub import bound_hub_credential_store
from composition.mcp.access import McpCallerContext
from composition.xray_export.mcp import _CallerBoundXrayImporter
from domain.errors import ToolSourceNotConnectedError
from domain.jira.data_center_credentials import JiraDataCenterCredential
from domain.tool_approval import ApprovalHints, PendingToolApproval, ToolApprovalPolicy
from infrastructure.agents.langgraph_tool_agent import LangGraphToolAgent
from infrastructure.config import (
    CredentialVaultSettings,
    DomainToolSettings,
    XraySettings,
    load_settings,
)
from infrastructure.connectors.jira.data_center import configured_instance_id
from packs.software_delivery.tools.create_xray_tests import TOOL_NAME, CreateXrayTestsTool
from packs.software_delivery.tools.xray_target import TOOL_NAME as TARGET_TOOL
from presentation.http.errors import problem_from_exception
from test.composition.jira.jira_fakes import (
    ACME,
    DC_BASE_URL,
    DC_TOKEN,
    DEFAULT_WORKSPACE_ID,
    connection,
    dc_settings,
    jira_settings,
    seed_workspace_edition,
    stores,
)
from test.packs.software_delivery.tools.test_create_xray_tests import (
    _candidate,
    _draft,
    _manual_case,
)

_XRAY_TARGET = frozenset({TARGET_TOOL})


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


def _dc_xray_settings(tmp_path: Path, *, token: str | None = DC_TOKEN):
    return replace(
        dc_settings(load_settings(), tmp_path, token=token),
        xray=XraySettings(deployment="server", project_key="QA", link_type="Test"),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )


def _save_cloud_grant(settings) -> None:
    seed_workspace_edition(settings, edition="cloud", workspace_id=DEFAULT_WORKSPACE_ID)
    _, grants = stores(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    grants.save(connection(site=ACME, project_keys=("QA",)))


def _caller() -> McpCallerContext:
    return McpCallerContext(
        DEFAULT_WORKSPACE_ID, "default", "prj_test", _XRAY_TARGET
    )


def _registry(settings):
    from composition.mcp.wiring import build_mcp_tool_registry

    return build_mcp_tool_registry(settings, retrieve=object())  # type: ignore[arg-type]


def _select_qa_pat(settings) -> None:
    store = bound_hub_credential_store(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    view = store.load()
    secrets = store.reveal()
    assert view is not None and secrets is not None and secrets.pat is not None
    store.save(
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id=view.configured_instance_id,
            connector_id=view.connector_id,
            pat=secrets.pat,
            account_name=view.account_name,
            project_keys=("QA",),
        )
    )


@pytest.fixture(autouse=True)
def _no_real_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must inject a fake Data Center client")

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient", _refuse
    )


def test_missing_cloud_xray_credentials_raise_source_not_connected(
    tmp_path: Path,
) -> None:
    settings = _cloud_settings(tmp_path)
    _save_cloud_grant(settings)

    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None

    with pytest.raises(SourceNotConnectedError):
        importer.schema()


def test_mcp_xray_target_maps_missing_cloud_credentials(
    tmp_path: Path,
) -> None:
    settings = _cloud_settings(tmp_path)
    _save_cloud_grant(settings)

    result = _registry(settings).invoke_authorized(_caller(), TARGET_TOOL, {})

    assert result.is_error is True
    assert result.code == "source_not_connected"


def test_mcp_proxy_maps_missing_cloud_credentials(tmp_path: Path) -> None:
    from composition.mcp.access import bind_caller

    settings = _cloud_settings(tmp_path)
    _save_cloud_grant(settings)

    with bind_caller(_caller()):
        with pytest.raises(ToolSourceNotConnectedError):
            _CallerBoundXrayImporter(settings).schema()


def test_mcp_xray_target_maps_expired_dc_oauth_without_refresh(
    tmp_path: Path,
) -> None:
    settings = _dc_xray_settings(tmp_path, token=None)
    store = bound_hub_credential_store(settings, workspace_id=DEFAULT_WORKSPACE_ID)
    store.save(
        JiraDataCenterCredential(
            credential_type="oauth",
            configured_instance_id=configured_instance_id(DC_BASE_URL),
            connector_id="jira_dc_conn_1",
            access_token="expired-dc-access-token",
            refresh_token=None,
            access_token_expires_at=time.time() - 10,
            account_name="Ada",
            project_keys=("QA",),
        )
    )

    result = _registry(settings).invoke_authorized(_caller(), TARGET_TOOL, {})

    assert result.is_error is True
    assert result.code == "source_not_connected"


def test_mcp_xray_target_maps_undecryptable_dc_pat(tmp_path: Path) -> None:
    settings = _dc_xray_settings(tmp_path)
    _select_qa_pat(settings)
    settings = replace(
        settings,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x43" * 32, key_version=1
        ),
    )

    first = _registry(settings).invoke_authorized(_caller(), TARGET_TOOL, {})
    second = _registry(settings).invoke_authorized(_caller(), TARGET_TOOL, {})

    assert first.is_error is True
    assert first.code == "source_not_connected"
    assert second.is_error is True
    assert second.code == "source_not_connected"


class _ScriptedModel:
    def __init__(self, messages: list[object]) -> None:
        self._messages = list(messages)

    def bind_tools(self, tools: object, *args: object, **kwargs: object):
        del tools, args, kwargs
        return self

    def invoke(self, messages: object, **_kwargs: object) -> object:
        del messages
        if not self._messages:
            return AIMessage(content="done")
        return self._messages.pop(0)


def test_chat_create_approval_maps_missing_cloud_credentials_to_409(
    tmp_path: Path,
) -> None:
    settings = _cloud_settings(tmp_path)
    _save_cloud_grant(settings)
    importer, _load_draft = _xray_tool_collaborators(
        settings, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert importer is not None
    draft = _draft(candidates=(_candidate("cand-1"),), cases=(_manual_case("cand-1"),))
    tool = CreateXrayTestsTool(load_draft=lambda _id: draft, importer=importer)
    model = _ScriptedModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "software_delivery__create_xray_tests",
                        "args": {"draft_id": "draft-1"},
                        "id": "xray-1",
                    }
                ],
            ),
            AIMessage(content="done"),
        ]
    )
    agent = LangGraphToolAgent(
        system_prompt="system",
        model_factory=lambda **_: model,
        checkpointer=InMemorySaver(),
        workspace_id="ws-hitl",
        approval_policy=ToolApprovalPolicy(),
        pending_args={},
        approval_hints={
            TOOL_NAME: ApprovalHints(
                title="Create Xray tests",
                summary="Create Jira Test issues in Xray.",
                destination_label="QA",
                selected_title_count=1,
            )
        },
    )

    pending = agent.run(
        "create xray tests", [tool], max_steps=4, conversation_id="c"
    )
    assert isinstance(pending.pending_approval, PendingToolApproval)

    with pytest.raises(SourceNotConnectedError) as raised:
        agent.resume_approval(
            conversation_id="c",
            approval_id=pending.pending_approval.approval_id,
            decision="approve",
        )

    problem = problem_from_exception(raised.value)
    assert problem.status == 409
    assert problem.code == "source_not_connected"
