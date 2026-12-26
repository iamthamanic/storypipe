"""Watertight procedural GLB prop builder package."""
from __future__ import annotations

from .bottles import (
    build_watertight_medicine_bottle as build_watertight_medicine_bottle,
    build_watertight_reagent_flask as build_watertight_reagent_flask,
)
from .glb import (
    _build_lathe_geometry as _build_lathe_geometry,
    _sha256_file as _sha256_file,
    _srgb_hex_to_linear_rgba as _srgb_hex_to_linear_rgba,
    _write_single_mesh_glb as _write_single_mesh_glb,
    check_mesh_topology as check_mesh_topology,
)
