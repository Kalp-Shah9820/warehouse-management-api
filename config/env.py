"""Small helpers for reading settings from environment variables.

A variable that is set but empty counts as missing, so the default applies.
"""
import os


def env_str(name, default=""):
    return os.environ.get(name, "").strip() or default


def env_bool(name, default=False):
    value = env_str(name)
    if not value:
        return default
    return value.lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    """Split a comma-separated value, dropping spaces and trailing slashes.

    Trailing slashes matter because browsers send origins without them, so
    "https://ui.example/" would never match.
    """
    items = (item.strip().rstrip("/") for item in env_str(name, default).split(","))
    return [item for item in items if item]
