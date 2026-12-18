"""Source adapter protocol for free CC0 environment packs/models."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class SourceAdapter(ABC):
    id: str
    display_name: str
    license_default: str = "CC0-1.0"
    homepage: str = ""

    @abstractmethod
    def search(self, query: str = "", *, limit: int = 20) -> list[dict[str, Any]]:
        """Return source asset descriptors (no download)."""

    @abstractmethod
    def fetch(self, asset_id: str, dest_dir, *, resolution: str = "1k") -> dict[str, Any]:
        """Download into dest_dir; return {files, license, meta, primary_path}."""


def list_adapters() -> dict[str, type[SourceAdapter]]:
    from .itch import ItchCC0Adapter
    from .kenney import KenneyAdapter
    from .opengameart import OpenGameArtAdapter
    from .polyhaven import PolyHavenAdapter
    from .polypizza import PolyPizzaAdapter
    from .quaternius import QuaterniusAdapter

    adapters = [
        PolyHavenAdapter,
        KenneyAdapter,
        QuaterniusAdapter,
        PolyPizzaAdapter,
        OpenGameArtAdapter,
        ItchCC0Adapter,
    ]
    return {a.id: a for a in adapters}
