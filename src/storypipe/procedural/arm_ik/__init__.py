"""Analytic 3D arm IK solver package."""
from __future__ import annotations

from .math_types import (
    ArmIKSolution as ArmIKSolution,
    ArmJointLimits as ArmJointLimits,
    ArmSpec as ArmSpec,
    _canonical_deg as _canonical_deg,
    _mat4_from_origin_y_and_ref_z as _mat4_from_origin_y_and_ref_z,
    _mat4_from_pos_quat as _mat4_from_pos_quat,
    _normalize as _normalize,
    _quat_normalize as _quat_normalize,
    _quat_to_rot3 as _quat_to_rot3,
    _unwrap_deg as _unwrap_deg,
)
from .solver import (
    project_arm_chain_to_2d as project_arm_chain_to_2d,
    solve_arm_ik_3d as solve_arm_ik_3d,
)
