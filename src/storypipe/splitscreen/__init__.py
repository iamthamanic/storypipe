"""Optional split-screen production feature (engine 0.9).

Inactive unless a project or plan enables it (`features.splitscreen`, `layout.regions`,
or `source_edit`). Series content (characters, colours, block lists) stays in the
series project; this package only composes named regions, source-time edits, and
speaker-badged captions.
"""
from __future__ import annotations

from .detect import active, cartoon_size, feature_config
from .layout import load_layout, scale_layout

__all__ = ["active", "cartoon_size", "feature_config", "load_layout", "scale_layout"]
