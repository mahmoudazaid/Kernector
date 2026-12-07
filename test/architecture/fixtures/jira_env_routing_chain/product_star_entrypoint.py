"""Product entrypoint that reaches headless via ``from … import *``."""

from .headless_adapter import *

__all__ = ["env_route"]
