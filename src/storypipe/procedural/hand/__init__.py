"""Procedural articulated hand rig and FK package."""
from __future__ import annotations

from .kinematics import (
    JointWorld as JointWorld,
    _rodrigues as _rodrigues,
    _rot_x as _rot_x,
    _rot_y as _rot_y,
    finger_tips as finger_tips,
    fk as fk,
)
from .rig import (
    Bone as Bone,
    FINGER_ORDER as FINGER_ORDER,
    HandProportions as HandProportions,
    JointLimit as JointLimit,
    _limits_for as _limits_for,
    build_bones as build_bones,
    clamp_pose as clamp_pose,
    couple_fingers as couple_fingers,
    open_pose as open_pose,
    side_scale as side_scale,
)
