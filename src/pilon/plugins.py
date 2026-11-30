"""Explicit, named plugin discovery. Listing never imports extension code."""
from dataclasses import dataclass
from importlib.metadata import entry_points


@dataclass(frozen=True)
class PluginInfo:
    name: str
    value: str
    distribution: str | None


def list_plugins() -> tuple[PluginInfo, ...]:
    return tuple(sorted((PluginInfo(e.name, e.value, e.dist.name if e.dist else None)
                         for e in entry_points(group="pilon.plugins")),
                        key=lambda e: (e.name, e.value)))


def load_plugin(name: str):
    """Load exactly one entry point; return its factory, without calling it.

Installed plugins are trusted Python code, not sandboxed. The caller chooses
which capability to instantiate and verifies its contract using pilon.testing.
"""
    matches = [e for e in entry_points(group="pilon.plugins") if e.name == name]
    if len(matches) != 1:
        raise ValueError("Plugin name must identify exactly one installed entry point")
    return matches[0].load()
