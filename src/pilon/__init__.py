"""PILON discovery workflows; extension contracts live in :mod:`pilon.sdk`.

The legacy discovery imports stay dependency-free. Import ``pilon.sdk`` for the
installed SDK, and ``pilon.runtime.LocalRuntime`` for its optional local runner.
Presentation and networking adapters load their extra dependencies on use.
"""
from .facets import Spec, explore

__version__ = "0.4.0a1"
__all__ = ["Spec", "explore"]
