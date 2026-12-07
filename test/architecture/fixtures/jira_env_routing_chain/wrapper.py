"""Thin re-export wrapper — product must not reach headless through this."""

from .headless_adapter import env_route as route

__all__ = ["route"]
