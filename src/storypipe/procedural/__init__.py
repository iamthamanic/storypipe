"""Isolated procedural hand / grasp PoC (gated; not on the produce path).

Modules:
  scene   — shared hybrid 2D/3D CRS, camera, anchors, project() (no private hand CRS)
  hand    — parametric anatomical hand hierarchy (FK, limits, thumb opposition)
  object  — object-centric collision / grip geometry (medicine bottle first)
  grasp   — candidate search + scoring (deterministic; no silent fallback)
  motion  — approach / close / hold / lift / rotate / place / release
  svg_render — Katulu-style SVG via shared project(); forearm on wrist
  poc     — headless runner writing private evidence frames

Off by default. CLI: ``storypipe procedural-hand --experimental ...``.
Does not alter compose / produce / interact contracts until visual acceptance.
Three.js must consume the same shared scene — never a hand-only coordinate system.
"""
from __future__ import annotations

POC_SCHEMA = "storypipe.procedural.hand_poc/0.1"
EXPERIMENTAL_FLAG = "--experimental"

__all__ = ["POC_SCHEMA", "EXPERIMENTAL_FLAG"]
