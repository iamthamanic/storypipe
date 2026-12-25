"""Part-rig posing and procedural body motion package."""
from __future__ import annotations

from .affine import (
    I as I,
    LIMB_RE as LIMB_RE,
    PT_RE as PT_RE,
    R as R,
    S as S,
    T as T,
    apply as apply,
    conj as conj,
    file_wrapper as file_wrapper,
    inv as inv,
    is_identity as is_identity,
    mul as mul,
    parse_transform as parse_transform,
    svg as svg,
)
from .attach import (
    _ARITY as _ARITY,
    NUM_RE as NUM_RE,
    TOKEN_RE as TOKEN_RE,
    anchor_point as anchor_point,
    apply_attachments as apply_attachments,
    apply_outfit as apply_outfit,
    path_points as path_points,
)
from .envelopes import (
    _env as _env,
    ease as ease,
    motion as motion,
    motion_matrix as motion_matrix,
)
from .joints import (
    _apply_joints as _apply_joints,
    _hand_joint_names as _hand_joint_names,
    _joint_matrix as _joint_matrix,
    _wrist_of as _wrist_of,
    anchor_local as anchor_local,
    facing_of as facing_of,
    GAZE_DEFAULTS as GAZE_DEFAULTS,
    gaze_pupils as gaze_pupils,
    grip_anchor_meta as grip_anchor_meta,
    joint_order as joint_order,
    joint_pivot as joint_pivot,
    matrix_angle as matrix_angle,
    outfit_art_names as outfit_art_names,
    outfit_part_variant as outfit_part_variant,
)
from .specs import (
    EASINGS as EASINGS,
    JOINT_CHANNELS as JOINT_CHANNELS,
    KEY_KINDS as KEY_KINDS,
    MOTIONS as MOTIONS,
    _lerp as _lerp,
    _view_value as _view_value,
    blend as blend,
    has_skeleton as has_skeleton,
    joint_values as joint_values,
    pose_names as pose_names,
    pose_spec as pose_spec,
    resolve_ik as resolve_ik,
    select_bend_parts as select_bend_parts,
)
from .pose import (
    LIMB_SCALES as LIMB_SCALES,
    _parents as _parents,
    _rewrite_limb as _rewrite_limb,
    _tag_hand_over_ids as _tag_hand_over_ids,
    _wrap as _wrap,
    apply_pose as apply_pose,
    swap_part as swap_part,
)
from .validate import (
    KEY_FIELDS as KEY_FIELDS,
    POSE_KEYS as POSE_KEYS,
    validate_attachments as validate_attachments,
    validate_keys as validate_keys,
    validate_rig as validate_rig,
)
