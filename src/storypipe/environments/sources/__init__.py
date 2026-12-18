"""CC0 environment source adapters."""
from __future__ import annotations

from .base import SourceAdapter, list_adapters
from .kenney import KenneyAdapter
from .opengameart import OpenGameArtAdapter
from .polyhaven import PolyHavenAdapter
from .polypizza import PolyPizzaAdapter
from .quaternius import QuaterniusAdapter
from .itch import ItchCC0Adapter

__all__ = [
    "SourceAdapter",
    "list_adapters",
    "PolyHavenAdapter",
    "KenneyAdapter",
    "QuaterniusAdapter",
    "PolyPizzaAdapter",
    "OpenGameArtAdapter",
    "ItchCC0Adapter",
]
