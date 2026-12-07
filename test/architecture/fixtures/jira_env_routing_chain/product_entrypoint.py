"""Workspace-aware product entrypoint that illegally routes via the wrapper."""

from .wrapper import route

__all__ = ["route"]
