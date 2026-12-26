"""Compatibility facade re-exporting grip-geometry helpers from power_grip_fit."""
from __future__ import annotations

from storypipe.procedural.power_grip_fit.geometry import (
    _SEARCH_PEN_CAP_MM as _SEARCH_PEN_CAP_MM,
    RIGID_OBJECT_DOF as RIGID_OBJECT_DOF,
    CylinderGripTarget as CylinderGripTarget,
    _cyl_sdf as _cyl_sdf,
    _finite_or_missing as _finite_or_missing,
    _grip_sdf_fn as _grip_sdf_fn,
    _hand_extents_mm as _hand_extents_mm,
    _rot_xz as _rot_xz,
    _rotation_of as _rotation_of,
    choose_lower_loss as choose_lower_loss,
    final_mesh_proof_status as final_mesh_proof_status,
    hard_constraints_allow as hard_constraints_allow,
    palm_samples_outside_gap_mm as palm_samples_outside_gap_mm,
    reduce_curls as reduce_curls,
    region_quota_floor as region_quota_floor,
    search_continues as search_continues,
)
from storypipe.procedural.power_grip_fit.intersections import (
    _TRI_PAIR_CACHE as _TRI_PAIR_CACHE,
    _count_finger_pair_tri_intersections as _count_finger_pair_tri_intersections,
    _get_finger_tri_pairs as _get_finger_tri_pairs,
    _measure_all_finger_self_intersections as _measure_all_finger_self_intersections,
    _measure_index_middle_clearance as _measure_index_middle_clearance,
    clear_index_middle_intersection as clear_index_middle_intersection,
    finger_self_intersections as finger_self_intersections,
)
from storypipe.procedural.power_grip_fit.splay_ops import (
    _apply_mcp_splay as _apply_mcp_splay,
    _apply_mcp_splay_search as _apply_mcp_splay_search,
    vtk_vs_three_vertex_samples as vtk_vs_three_vertex_samples,
)
