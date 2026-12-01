"""Workspace AI provider application use cases."""

from application.providers.credentials import (
    CreateWorkspaceCredential,
    CreateWorkspaceCredentialRequest,
    DisableWorkspaceCredential,
    GetActiveWorkspaceCredential,
    ListWorkspaceCredentials,
    ReplaceWorkspaceCredential,
    RevokeWorkspaceCredential,
    RotateWorkspaceCredential,
    key_hint_for_secret,
)
from application.providers.deployment_credentials import (
    CreateDeploymentCredential,
    CreateDeploymentCredentialRequest,
    DisableDeploymentCredential,
    GetActiveDeploymentCredential,
    ListDeploymentCredentials,
    ReplaceDeploymentCredential,
    RevokeDeploymentCredential,
    RotateDeploymentCredential,
)
from application.providers.materialize import (
    MaterializeChatModel,
    MaterializeEmbeddingModel,
)
from application.providers.profiles import (
    ActivateWorkspaceAiProfile,
    ActivateWorkspaceAiProfileRequest,
    EnvAiFallbackView,
    ResolveWorkspaceAiProfile,
    map_env_fallback_profile,
)
from application.providers.promote_deployment_ai import (
    PromoteDeploymentAi,
    PromoteDeploymentAiError,
    PromoteDeploymentAiResult,
)
from application.providers.list_workspaces_needing_embedding_reindex import (
    ListWorkspacesNeedingEmbeddingReindex,
)
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from application.providers.save_system_ai_settings import (
    GetSystemAiSettings,
    SaveSystemAiSettings,
    SaveSystemAiSettingsRequest,
)
from application.providers.system_ai import (
    GetSystemAiConfiguration,
    UpsertSystemAiConfiguration,
    UpsertSystemAiConfigurationRequest,
)

__all__ = [
    "ActivateWorkspaceAiProfile",
    "ActivateWorkspaceAiProfileRequest",
    "CreateDeploymentCredential",
    "CreateDeploymentCredentialRequest",
    "CreateWorkspaceCredential",
    "CreateWorkspaceCredentialRequest",
    "DisableDeploymentCredential",
    "DisableWorkspaceCredential",
    "EnvAiFallbackView",
    "GetActiveDeploymentCredential",
    "GetActiveWorkspaceCredential",
    "GetSystemAiConfiguration",
    "GetSystemAiSettings",
    "ListDeploymentCredentials",
    "ListWorkspaceCredentials",
    "ListWorkspacesNeedingEmbeddingReindex",
    "MaterializeChatModel",
    "MaterializeEmbeddingModel",
    "PromoteDeploymentAi",
    "PromoteDeploymentAiError",
    "PromoteDeploymentAiResult",
    "ReplaceDeploymentCredential",
    "ReplaceWorkspaceCredential",
    "ResolveDeploymentAiPurpose",
    "ResolveWorkspaceAiProfile",
    "RevokeDeploymentCredential",
    "RevokeWorkspaceCredential",
    "RotateDeploymentCredential",
    "RotateWorkspaceCredential",
    "SaveSystemAiSettings",
    "SaveSystemAiSettingsRequest",
    "UpsertSystemAiConfiguration",
    "UpsertSystemAiConfigurationRequest",
    "key_hint_for_secret",
    "map_env_fallback_profile",
]
