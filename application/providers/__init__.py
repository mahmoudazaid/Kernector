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

__all__ = [
    "ActivateWorkspaceAiProfile",
    "ActivateWorkspaceAiProfileRequest",
    "CreateWorkspaceCredential",
    "CreateWorkspaceCredentialRequest",
    "DisableWorkspaceCredential",
    "EnvAiFallbackView",
    "GetActiveWorkspaceCredential",
    "ListWorkspaceCredentials",
    "MaterializeChatModel",
    "MaterializeEmbeddingModel",
    "ReplaceWorkspaceCredential",
    "ResolveWorkspaceAiProfile",
    "RevokeWorkspaceCredential",
    "RotateWorkspaceCredential",
    "key_hint_for_secret",
    "map_env_fallback_profile",
]
