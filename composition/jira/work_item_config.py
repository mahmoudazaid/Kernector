"""Jira Cloud / Data Center work-item configuration discovery (#410).

Binds the provider-agnostic ``WorkItemConfigurationDiscovery`` port to the Hub
workspace connection: edition, site, credentials, and project selection come
only from the trusted workspace (#496), never from tool arguments. The adapter
maps Jira-shaped metadata from ``infrastructure.connectors.jira`` to the
neutral application contract and keeps Jira field/type/status ids behind
``provider_key`` and the opaque ``provider_metadata`` bag.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TypeVar

from application.errors import JiraNotConnectedError
from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    UnsupportedCapabilityError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    EditConfiguration,
    ProjectConfiguration,
    ProviderOption,
    Section,
    TransitionConfiguration,
    TransitionOption,
    WorkItemCaller,
)
from composition.jira.edition import require_workspace_jira_edition
from domain.auth.ports import MembershipStore
from domain.errors import ConnectorAuthError, ConnectorNotFoundError
from domain.jira.ports import WorkspaceJiraConfigStore
from infrastructure.config import Settings
from infrastructure.connectors.jira.meta_fields import (
    MetaField,
    option_identity,
    option_label,
)
from infrastructure.connectors.jira.work_item_meta import (
    Edition,
    JiraWorkItemMetaReader,
    UserMeta,
)

_T = TypeVar("_T")

MAX_SECTION_ITEMS = 500
MAX_ALLOWED_VALUES = 100

_SCALAR_KINDS: Mapping[str, str] = {
    "string": "text",
    "number": "number",
    "date": "date",
    "datetime": "datetime",
    "user": "user",
    "option": "choice",
    "option-with-child": "choice",
    "priority": "choice",
    "resolution": "choice",
    "securitylevel": "choice",
    "group": "group",
    "component": "component",
    "version": "version",
    "project": "project",
    "issuetype": "work_item_type",
    "issuelink": "link",
    "status": "state",
    "attachment": "attachment",
}

ReaderRunner = Callable[[Callable[[JiraWorkItemMetaReader], _T]], _T]


class JiraWorkItemConfigurationDiscovery:
    """``WorkItemConfigurationDiscovery`` over a Hub-bound Jira connection.

    Args:
        run: Executes ``operation(reader)`` with a ready, authenticated
            reader (token refresh and edition routing live in the runner).
    """

    def __init__(self, run: ReaderRunner) -> None:
        self._run = run

    def owning_project(self, work_item: str) -> str:
        return self._run(lambda reader: reader.owning_project(work_item))

    def project_configuration(self, project: str) -> ProjectConfiguration:
        def read(reader: JiraWorkItemMetaReader) -> ProjectConfiguration:
            # Components first: a missing project is "not found" here, so a 404
            # on the later listings means that capability is unsupported.
            components = reader.components(project)
            try:
                types = Section.of(
                    *_cap(tuple(_type_option(t) for t in reader.issue_types(project)))
                )
            except ConnectorNotFoundError:
                raise UnsupportedCapabilityError() from None
            try:
                links = tuple(
                    ProviderOption(
                        provider_key=link.type_id,
                        display_name=link.name,
                        kind="link_type",
                        provider_metadata=_meta(inward=link.inward, outward=link.outward),
                    )
                    for link in reader.link_types()
                )
                link_section = Section.of(*_cap(links))
            except ConnectorNotFoundError:
                link_section = Section.unsupported()
            component_options = tuple(
                ProviderOption(c.component_id, c.name, "component") for c in components
            )
            return ProjectConfiguration(
                project=project,
                work_item_types=types,
                components=Section.of(*_cap(component_options)),
                link_types=link_section,
            )

        return self._run(read)

    def create_configuration(
        self, project: str, work_item_type: str, search: str | None
    ) -> CreateConfiguration:
        def read(reader: JiraWorkItemMetaReader) -> CreateConfiguration:
            try:
                types = reader.issue_types(project)
            except ConnectorNotFoundError:
                reader.components(project)  # missing project raises not-found
                raise UnsupportedCapabilityError() from None
            wanted = work_item_type.strip().casefold()
            chosen = next(
                (
                    t
                    for t in types
                    if t.type_id.casefold() == wanted or t.name.casefold() == wanted
                ),
                None,
            )
            if chosen is None:
                raise WorkItemNotFoundError()
            try:
                fields = Section.of(
                    *_cap(
                        tuple(
                            _field(f) for f in reader.create_fields(project, chosen.type_id)
                        )
                    )
                )
            except ConnectorNotFoundError:
                fields = Section.unsupported()
            return CreateConfiguration(
                project=project,
                work_item_type=_type_option(chosen),
                fields=fields,
                assignable_users=_users(reader, project, search),
            )

        return self._run(read)

    def edit_configuration(
        self, work_item: str, project: str, search: str | None
    ) -> EditConfiguration:
        def read(reader: JiraWorkItemMetaReader) -> EditConfiguration:
            try:
                fields = Section.of(
                    *_cap(tuple(_field(f) for f in reader.edit_fields(work_item)))
                )
            except ConnectorNotFoundError:
                fields = Section.unsupported()
            return EditConfiguration(
                work_item=work_item,
                project=project,
                fields=fields,
                assignable_users=_users(reader, project, search),
            )

        return self._run(read)

    def transition_configuration(
        self, work_item: str, project: str
    ) -> TransitionConfiguration:
        def read(reader: JiraWorkItemMetaReader) -> TransitionConfiguration:
            try:
                transitions = tuple(
                    TransitionOption(
                        provider_key=t.transition_id,
                        display_name=t.name,
                        target_state=(
                            ProviderOption(
                                provider_key=t.target_id or t.target_name or "",
                                display_name=t.target_name or t.target_id or "",
                                kind="state",
                            )
                            if (t.target_id or t.target_name)
                            else None
                        ),
                        fields=tuple(_field(f) for f in t.fields),
                    )
                    for t in reader.transitions(work_item)
                )
            except ConnectorNotFoundError:
                return TransitionConfiguration(work_item, project, Section.unsupported())
            return TransitionConfiguration(
                work_item, project, Section.of(*_cap(transitions))
            )

        return self._run(read)


class JiraWorkspaceAccessAuthorizer:
    """Workspace membership plus Hub project selection.

    A project is authorized only when it is in the workspace's saved Jira
    project selection. The selection is read on every call so a changed
    selection takes effect immediately. Active System Admin may enter without
    membership; project selection still applies (#509).
    """

    def __init__(
        self,
        *,
        workspace_id: str,
        memberships: MembershipStore,
        selected_project_keys: Callable[[], Sequence[str]],
        membership_independent: Callable[[str], bool] | None = None,
    ) -> None:
        self._workspace_id = workspace_id
        self._memberships = memberships
        self._selected_project_keys = selected_project_keys
        self._membership_independent = membership_independent

    def authorize_workspace(self, caller: WorkItemCaller) -> None:
        if not caller.user_id or caller.workspace_id != self._workspace_id:
            raise PermissionDeniedError()
        if (
            self._membership_independent is not None
            and self._membership_independent(caller.user_id)
        ):
            return
        membership = self._memberships.get_membership(caller.user_id, self._workspace_id)
        if membership is None or membership.status != "active":
            raise PermissionDeniedError()

    def authorize_project(self, caller: WorkItemCaller, project: str) -> None:
        self.authorize_workspace(caller)
        selected = {key.strip().upper() for key in self._selected_project_keys()}
        if not selected:
            raise MissingConfigurationError(
                "Select Jira projects for this workspace before discovering configuration."
            )
        if project.strip().upper() not in selected:
            raise PermissionDeniedError()


def build_work_item_config_discovery(
    settings: Settings,
    workspace_id: str,
    *,
    config_store: WorkspaceJiraConfigStore | None = None,
    memberships: MembershipStore | None = None,
    cloud_connection_store=None,
    cloud_gateway=None,
    cloud_client_factory: Callable[[str, str], object] | None = None,
    dc_credential_store=None,
    dc_client_factory: Callable[[str, str], object] | None = None,
) -> DiscoverWorkItemConfiguration:
    """Build the discovery use case for one trusted workspace.

    No network call happens at build time. Edition is read from the workspace
    Hub row on every discovery, so an unset edition fails closed as missing
    configuration. The keyword seams exist for offline tests.
    """
    from composition.xray_export.destination import workspace_jira_selection

    if memberships is None:
        from composition.auth import build_auth_store

        memberships = build_auth_store(settings)

    from composition.auth.authorization import is_active_system_admin

    def run(operation: Callable[[JiraWorkItemMetaReader], _T]) -> _T:
        from composition.errors import JiraConnectorError

        try:
            edition: Edition = require_workspace_jira_edition(
                settings, workspace_id=workspace_id, config_store=config_store
            )
            if edition == "data_center":
                return _run_data_center(
                    settings,
                    workspace_id,
                    operation,
                    credential_store=dc_credential_store,
                    client_factory=dc_client_factory,
                )
            return _run_cloud(
                settings,
                workspace_id,
                operation,
                connection_store=cloud_connection_store,
                gateway=cloud_gateway,
                client_factory=cloud_client_factory,
            )
        except JiraConnectorError as error:
            # Refresh / transport failures from Hub Cloud or DC must surface as
            # connection_failed, not escape the discovery taxonomy.
            raise ConnectionFailedError() from error

    def selected_keys() -> tuple[str, ...]:
        return workspace_jira_selection(
            settings, workspace_id=workspace_id, config_store=config_store
        ).project_keys

    return DiscoverWorkItemConfiguration(
        workspace_id=workspace_id,
        authorizer=JiraWorkspaceAccessAuthorizer(
            workspace_id=workspace_id,
            memberships=memberships,
            selected_project_keys=selected_keys,
            membership_independent=lambda uid: is_active_system_admin(
                memberships, uid
            ),
        ),
        discovery=JiraWorkItemConfigurationDiscovery(run),
    )


def _run_cloud(
    settings: Settings,
    workspace_id: str,
    operation: Callable[[JiraWorkItemMetaReader], _T],
    *,
    connection_store,
    gateway,
    client_factory,
) -> _T:
    from composition.jira.cloud import (
        _client,
        _gateway,
        _require_grant,
        _require_site,
        _with_access_token,
    )

    tokens, connection = _require_grant(
        settings, workspace_id=workspace_id, connection_store=connection_store
    )
    site = _require_site(connection)

    class _LazyGateway:
        def __getattr__(self, name: str):
            return getattr(_gateway(settings, gateway), name)

    def _with_reader(token: str) -> _T:
        client = _client(client_factory, token, site.cloud_id)
        return operation(JiraWorkItemMetaReader(client, "cloud"))  # type: ignore[arg-type]

    return _with_access_token(
        tokens, connection, gateway or _LazyGateway(), _with_reader
    )


def _run_data_center(
    settings: Settings,
    workspace_id: str,
    operation: Callable[[JiraWorkItemMetaReader], _T],
    *,
    credential_store,
    client_factory,
) -> _T:
    from composition.jira.data_center_hub import bound_hub_credential_store, with_hub_bearer

    store = bound_hub_credential_store(
        settings, workspace_id=workspace_id, credential_store=credential_store
    )
    if store.load() is None:
        raise JiraNotConnectedError("Jira Data Center is not connected for this workspace")
    return with_hub_bearer(
        store,
        settings=settings,
        client_factory=client_factory,
        operation=lambda client: operation(
            JiraWorkItemMetaReader(client, "data_center")  # type: ignore[arg-type]
        ),
    )


def _users(
    reader: JiraWorkItemMetaReader, project: str, search: str | None
) -> Section[AssignableUser]:
    try:
        users, truncated = reader.assignable_users(project_key=project, search=search)
    except ConnectorNotFoundError:
        return Section.unsupported()
    except ConnectorAuthError as error:
        # Missing ``read:jira-user`` (or a project-level deny) is permission
        # denied for this search — do not re-raise into ``_with_access_token``,
        # which would wipe the workspace grant on retry.
        raise PermissionDeniedError() from error
    return Section.of(tuple(_user(u) for u in users), truncated=truncated)


def _user(user: UserMeta) -> AssignableUser:
    return AssignableUser(user.user_ref, user.display_name, user.active)


def _type_option(issue_type) -> ProviderOption:
    return ProviderOption(
        provider_key=issue_type.type_id,
        display_name=issue_type.name,
        kind="work_item_type",
        supported_operations=("create",),
        provider_metadata=_meta(subtask=issue_type.subtask, description=issue_type.description),
    )


def _field(field: MetaField) -> ConfigurationField:
    allowed: tuple[ProviderOption, ...] | None = None
    truncated = False
    if field.allowed_raw is not None:
        options = tuple(
            option
            for option in (_allowed_option(o) for o in field.allowed_raw)
            if option is not None
        )
        allowed = options[:MAX_ALLOWED_VALUES]
        truncated = len(options) > MAX_ALLOWED_VALUES
    mode = (
        "inline"
        if allowed is not None
        else "search_required"
        if field.has_search_source
        else "none"
    )
    return ConfigurationField(
        provider_key=field.field_id,
        display_name=field.name,
        kind=_field_kind(field),
        required=field.required,
        has_default=field.has_default,
        default=_default(field.default_value),
        supported_operations=field.operations,
        allowed_values=allowed,
        allowed_values_mode=mode,  # type: ignore[arg-type]
        custom=field.is_custom,
        provider_metadata=_meta(
            schema_type=field.schema_type,
            schema_items=field.schema_items,
            schema_custom=field.schema_custom,
            allowed_values_truncated=True if truncated else None,
            is_assignee=True if field.schema_system == "assignee" else None,
        ),
    )


def _field_kind(field: MetaField) -> str:
    base = field.schema_items if field.is_array else field.schema_type
    kind = _SCALAR_KINDS.get(base or "", "other")
    return f"multi_{kind}" if field.is_array else kind


def _allowed_option(option: Mapping[str, object]) -> ProviderOption | None:
    identity = option_identity(option)
    if identity is None:
        return None
    return ProviderOption(identity, option_label(option) or identity, "allowed_value")


def _default(
    value: object,
) -> ProviderOption | tuple[ProviderOption, ...] | str | int | float | bool | None:
    if isinstance(value, Mapping):
        return _allowed_option(value)
    if isinstance(value, list | tuple):
        options = tuple(
            option
            for option in (
                _allowed_option(entry) if isinstance(entry, Mapping) else None
                for entry in value
            )
            if option is not None
        )
        return options or None
    if isinstance(value, str | int | float | bool):
        return value
    return None


def _meta(**values: str | int | float | bool | None) -> dict[str, str | int | float | bool | None]:
    return {key: value for key, value in values.items() if value is not None}


def _cap(items: tuple[_T, ...]) -> tuple[tuple[_T, ...], bool]:
    if len(items) > MAX_SECTION_ITEMS:
        return items[:MAX_SECTION_ITEMS], True
    return items, False
