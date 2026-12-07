"""Product entrypoint that reaches headless via ``from . import submodule``."""

from . import headless_adapter

__all__ = ["headless_adapter"]
