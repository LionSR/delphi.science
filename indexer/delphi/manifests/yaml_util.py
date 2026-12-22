"""Shared fast YAML loading utilities for repository manifests and mission parsers."""

from __future__ import annotations

from typing import Any


def safe_yaml_load(text: str, *, default: Any = None) -> Any:
    """Loads YAML with libyaml `CSafeLoader` when available, falling back to `SafeLoader`.

    Returns `default` when `text` is empty/non-string, malformed, parses to `None`, or PyYAML is unavailable.
    """
    if not isinstance(text, str) or not text.strip():
        return default
    try:
        import yaml
    except ImportError:
        return default
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        loaded = yaml.load(text, Loader=loader)
    except (yaml.YAMLError, ValueError, RecursionError):
        return default
    return default if loaded is None else loaded


def safe_yaml_dict(text: str) -> dict[str, Any]:
    """Loads a YAML mapping, returning `{}` for empty, malformed, or non-dict documents."""
    doc = safe_yaml_load(text)
    return doc if isinstance(doc, dict) else {}
