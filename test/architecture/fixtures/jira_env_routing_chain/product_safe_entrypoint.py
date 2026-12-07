"""Workspace-aware product entrypoint that only imports ordinary shared config."""

from .shared_config import Settings, load_settings

__all__ = ["Settings", "load_settings"]
