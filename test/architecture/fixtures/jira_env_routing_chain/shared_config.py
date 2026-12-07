"""Ordinary shared settings stand-in — not env routing by itself."""


class Settings:
    """Stand-in for infrastructure.config.Settings."""


def load_settings() -> Settings:
    """Stand-in for infrastructure.config.load_settings."""
    return Settings()
