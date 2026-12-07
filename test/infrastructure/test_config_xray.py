"""XRAY_* environment loading: disabled by default, validated, secrets masked."""

from __future__ import annotations

import pytest

from infrastructure.config import XraySettings, load_settings

SECRET = "xray-client-secret-XYZ"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in (
        "XRAY_DEPLOYMENT",
        "XRAY_PROJECT_KEY",
        "XRAY_LINK_TYPE",
        "XRAY_CLIENT_ID",
        "XRAY_CLIENT_SECRET",
        "XRAY_JIRA_CLOUD_ID",
        "XRAY_CLOUD_BASE_URL",
        "XRAY_TEST_TAG",
        "XRAY_STORY_TAG",
        "XRAY_MANUAL_TAGS",
        "XRAY_DEFAULT_COMPONENT",
        "XRAY_STORY_ISSUE_TYPES",
        "JIRA_OAUTH_CLIENT_ID",
        "JIRA_OAUTH_CLIENT_SECRET",
        "JIRA_DC_BASE_URL",
        "JIRA_DC_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _cloud(env: pytest.MonkeyPatch) -> None:
    env.setenv("XRAY_DEPLOYMENT", "cloud")
    env.setenv("XRAY_PROJECT_KEY", "QA")
    env.setenv("XRAY_CLIENT_ID", "client-id")
    env.setenv("XRAY_CLIENT_SECRET", SECRET)
    env.setenv("XRAY_JIRA_CLOUD_ID", "cloud-acme")


def test_xray_is_disabled_by_default(env: pytest.MonkeyPatch) -> None:
    xray = load_settings().xray

    assert xray == XraySettings()
    assert xray.configured is False


def test_cloud_settings_load_with_defaults(env: pytest.MonkeyPatch) -> None:
    _cloud(env)

    xray = load_settings().xray

    assert xray.configured is True
    assert xray.deployment == "cloud"
    assert xray.project_key == "QA"
    assert xray.link_type == "Test"
    assert xray.client_id == "client-id"
    assert xray.client_secret == SECRET
    assert xray.jira_cloud_id == "cloud-acme"
    assert xray.cloud_base_url == "https://xray.cloud.getxray.app"
    assert SECRET not in repr(xray)


def test_deployment_and_link_type_are_normalised(env: pytest.MonkeyPatch) -> None:
    _cloud(env)
    env.setenv("XRAY_DEPLOYMENT", " Cloud ")
    env.setenv("XRAY_LINK_TYPE", " Tests ")

    xray = load_settings().xray

    assert (xray.deployment, xray.link_type) == ("cloud", "Tests")


def test_blank_link_type_disables_linking(env: pytest.MonkeyPatch) -> None:
    _cloud(env)
    env.setenv("XRAY_LINK_TYPE", " ")

    assert load_settings().xray.link_type == ""


@pytest.mark.parametrize(
    "missing",
    ["XRAY_PROJECT_KEY", "XRAY_CLIENT_ID", "XRAY_CLIENT_SECRET", "XRAY_JIRA_CLOUD_ID"],
)
def test_cloud_requires_project_and_credentials(env: pytest.MonkeyPatch, missing: str) -> None:
    _cloud(env)
    env.delenv(missing)

    with pytest.raises(ValueError, match=missing) as caught:
        load_settings()

    assert SECRET not in str(caught.value)


@pytest.mark.parametrize("key", ["qa", "Q-A", "1QA", "QA PROJECT"])
def test_project_key_must_be_a_jira_project_key(env: pytest.MonkeyPatch, key: str) -> None:
    _cloud(env)
    env.setenv("XRAY_PROJECT_KEY", key)

    with pytest.raises(ValueError, match="XRAY_PROJECT_KEY"):
        load_settings()


def test_unknown_deployment_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("XRAY_DEPLOYMENT", "hybrid")

    with pytest.raises(ValueError, match="XRAY_DEPLOYMENT"):
        load_settings()


@pytest.mark.parametrize(
    "url", ["http://xray.example.test", "https://user:pw@xray.example.test", "https://x?y=1"]
)
def test_cloud_base_url_must_be_plain_https(env: pytest.MonkeyPatch, url: str) -> None:
    _cloud(env)
    env.setenv("XRAY_CLOUD_BASE_URL", url)

    with pytest.raises(ValueError, match="XRAY_CLOUD_BASE_URL"):
        load_settings()


def test_server_loads_without_process_jira_dc_credentials(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("XRAY_DEPLOYMENT", "server")
    env.setenv("XRAY_PROJECT_KEY", "QA")

    settings = load_settings()

    assert settings.xray.configured is True
    assert settings.xray.deployment == "server"
    assert settings.xray.client_id is None
    assert settings.xray.client_secret is None
    assert settings.jira_data_center is None


def test_server_loads_alongside_jira_cloud_oauth(env: pytest.MonkeyPatch) -> None:
    env.setenv("XRAY_DEPLOYMENT", "server")
    env.setenv("XRAY_PROJECT_KEY", "QA")
    env.setenv("JIRA_OAUTH_CLIENT_ID", "jira-oauth-client")
    env.setenv("JIRA_OAUTH_CLIENT_SECRET", "jira-oauth-secret")

    settings = load_settings()

    assert settings.xray.configured is True
    assert settings.xray.deployment == "server"
    assert settings.jira_oauth is not None
    assert settings.jira_data_center is None


def test_test_file_tag_names_default_without_a_deployment(env: pytest.MonkeyPatch) -> None:
    xray = load_settings().xray

    assert xray.configured is False
    assert (xray.test_tag, xray.story_tag, xray.manual_tags) == (
        "XRay",
        "Story",
        ("manual", "scaffold"),
    )


def test_test_file_tag_names_are_read_from_the_environment(env: pytest.MonkeyPatch) -> None:
    env.setenv("XRAY_TEST_TAG", " TestKey ")
    env.setenv("XRAY_STORY_TAG", "Requirement")
    env.setenv("XRAY_MANUAL_TAGS", " manual , todo,draft ")

    xray = load_settings().xray

    assert (xray.test_tag, xray.story_tag, xray.manual_tags) == (
        "TestKey",
        "Requirement",
        ("manual", "todo", "draft"),
    )


def test_test_file_tag_names_survive_a_configured_deployment(env: pytest.MonkeyPatch) -> None:
    _cloud(env)
    env.setenv("XRAY_TEST_TAG", "TestKey")

    assert load_settings().xray.test_tag == "TestKey"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("XRAY_TEST_TAG", "X Ray"),
        ("XRAY_TEST_TAG", "@XRay"),
        ("XRAY_STORY_TAG", "Story:"),
        ("XRAY_STORY_TAG", "St=ory"),
        ("XRAY_TEST_TAG", "X|Ray"),
        ("XRAY_TEST_TAG", "ABC-1"),
        ("XRAY_MANUAL_TAGS", "manual,,todo"),
        ("XRAY_MANUAL_TAGS", "manual, ,todo"),
        ("XRAY_MANUAL_TAGS", "manual,to do"),
        ("XRAY_MANUAL_TAGS", "manual,MANUAL"),
        ("XRAY_MANUAL_TAGS", "manual,xray"),
        ("XRAY_STORY_TAG", "xray"),
    ],
)
def test_invalid_test_file_tag_names_are_rejected(
    env: pytest.MonkeyPatch, name: str, value: str
) -> None:
    env.setenv(name, value)

    with pytest.raises(ValueError, match=name):
        load_settings()


def test_default_component_is_unset_by_default_and_blank_means_unset(
    env: pytest.MonkeyPatch,
) -> None:
    _cloud(env)
    assert load_settings().xray.default_component is None

    env.setenv("XRAY_DEFAULT_COMPONENT", "   ")
    assert load_settings().xray.default_component is None


def test_default_component_is_trimmed(env: pytest.MonkeyPatch) -> None:
    _cloud(env)
    env.setenv("XRAY_DEFAULT_COMPONENT", "  Checkout  ")

    assert load_settings().xray.default_component == "Checkout"


def test_story_issue_types_default_to_story(env: pytest.MonkeyPatch) -> None:
    _cloud(env)

    assert load_settings().xray.story_issue_types == ("Story",)


def test_story_issue_types_are_parsed_and_trimmed(env: pytest.MonkeyPatch) -> None:
    _cloud(env)
    env.setenv("XRAY_STORY_ISSUE_TYPES", " Story , User Story,10001 ")

    assert load_settings().xray.story_issue_types == ("Story", "User Story", "10001")


@pytest.mark.parametrize("value", ["Story,,Epic", "Story, ", "Story,story"])
def test_invalid_story_issue_types_are_rejected(env: pytest.MonkeyPatch, value: str) -> None:
    _cloud(env)
    env.setenv("XRAY_STORY_ISSUE_TYPES", value)

    with pytest.raises(ValueError, match="XRAY_STORY_ISSUE_TYPES"):
        load_settings()
