"""Katulu-style SVG cartoon render of the procedural hand + bottle + forearm stub.

Style tokens from existing series assets:
  stroke #302c32 width ~2.5, fill #a8b78f, round caps/joins.
Attaches a simple forearm sleeve so the wrist transition can be judged.
Bottle art comes from the series ``medicine_bottle.svg`` (or bundled twin).
Not production compose — PoC only.
"""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from .hand import HandProportions, build_bones, fk
from .motion import FrameState
from .object import KATULU_MEDICINE_BOTTLE, CylinderObject
from .scene import POC_CLOSEUP_CAMERA, CameraSpec, forearm_attach_anchor, project_world_to_svg

STROKE = "#302c32"
FILL = "#a8b78f"
SW = 2.5


def _project(p, view: str, cam: CameraSpec, width: int, height: int) -> tuple[float, float]:
    """Shared-scene projection (same fn as Three.js path must use)."""
    sx, sy, _ = project_world_to_svg(p, cam, view=view, width=width, height=height)
    return (sx, sy)


def _depth(p, view: str, cam: CameraSpec, width: int, height: int) -> float:
    return project_world_to_svg(p, cam, view=view, width=width, height=height)[2]


def _capsule_path(a, b, r, view, cam, width, height) -> str:
    p0 = _project(a, view, cam, width, height)
    p1 = _project(b, view, cam, width, height)
    pr = max(2.0, r * cam.px_per_meter)
    return (
        f'<line x1="{p0[0]:.2f}" y1="{p0[1]:.2f}" x2="{p1[0]:.2f}" y2="{p1[1]:.2f}" '
        f'stroke="{STROKE}" stroke-width="{pr + SW:.2f}" stroke-linecap="round"/>'
        f'<line x1="{p0[0]:.2f}" y1="{p0[1]:.2f}" x2="{p1[0]:.2f}" y2="{p1[1]:.2f}" '
        f'stroke="{FILL}" stroke-width="{pr:.2f}" stroke-linecap="round"/>'
    )


def _bottle_group(center, yaw, view, cam, width, height,
                  obj: CylinderObject | None = None) -> str:
    """Place series bottle SVG in shared world via the scene camera (no private CRS)."""
    obj = obj or KATULU_MEDICINE_BOTTLE
    # Project grip/body centre; scale art so diameter_px maps to world diameter.
    c = _project(center, view, cam, width, height)
    diam_px_screen = max(4.0, (2.0 * obj.radius) * cam.px_per_meter)
    scale = diam_px_screen / float(obj.diameter_px)
    # Art grip at (60,80); shift so grip lands on projected centre. Yaw ≈ billboard for PoC.
    gx, gy = obj.grip_at_px
    deg = math.degrees(yaw) if view == "front" else 0.0
    if view == "side":
        deg = 0.0
        # Flatten: side view shows thinner silhouette — keep art but note in label
    elif view in ("q34", "three_quarter"):
        deg = math.degrees(yaw) + 25.0
    inner = obj.svg_inner or ""
    return (
        f'<g id="bottle" data-scene-parent="world" data-prop="medicine_bottle" '
        f'data-grip="wrap_M" transform="translate({c[0]:.2f},{c[1]:.2f}) '
        f'rotate({deg:.2f}) scale({scale:.5f}) translate({-gx:.2f},{-gy:.2f})">'
        f"{inner}"
        f"</g>"
    )


def _forearm(wrist_xyz, view, cam, width, height) -> str:
    """Forearm stub in shared world, parented to wrist (not a private hand CRS)."""
    attach = forearm_attach_anchor(wrist_xyz)
    elbow = attach.xyz
    p_w = _project(wrist_xyz, view, cam, width, height)
    p_e = _project(elbow, view, cam, width, height)
    pr = 9.0
    return (
        f'<g id="forearm" data-scene-parent="wrist" data-anchor="forearm_attach">'
        f'<line x1="{p_e[0]:.2f}" y1="{p_e[1]:.2f}" x2="{p_w[0]:.2f}" y2="{p_w[1]:.2f}" '
        f'stroke="{STROKE}" stroke-width="{pr + SW:.2f}" stroke-linecap="round"/>'
        f'<line x1="{p_e[0]:.2f}" y1="{p_e[1]:.2f}" x2="{p_w[0]:.2f}" y2="{p_w[1]:.2f}" '
        f'stroke="{FILL}" stroke-width="{pr:.2f}" stroke-linecap="round"/>'
        f'<circle cx="{p_w[0]:.2f}" cy="{p_w[1]:.2f}" r="4.5" fill="{FILL}" stroke="{STROKE}" stroke-width="2"/>'
        f"</g>"
    )


def render_frame(state: FrameState, *, view: str = "front", width: int = 480, height: int = 480,
                 cam: CameraSpec | None = None, side: str = "right",
                 props: HandProportions | None = None,
                 bottle: CylinderObject | None = None) -> str:
    """Rasterize one frame using the **shared** scene camera / projection."""
    cam = cam or POC_CLOSEUP_CAMERA
    props = props or HandProportions.katulu_rig2()
    bottle = bottle or KATULU_MEDICINE_BOTTLE
    bones = build_bones(props, side=side)
    joints = fk(
        bones, state.pose, props,
        wrist_xyz=state.wrist_xyz, wrist_yaw=state.wrist_yaw,
        wrist_pitch=state.wrist_pitch, wrist_roll=state.wrist_roll,
    )

    def depth_tip(j):
        return _depth(j.tip, view, cam, width, height)

    bottle_depth = _depth(state.bottle_xyz, view, cam, width, height)
    hand_depth = sum(depth_tip(j) for j in joints) / max(1, len(joints))

    layers = []
    layers.append(_forearm(state.wrist_xyz, view, cam, width, height))
    bottle_g = _bottle_group(state.bottle_xyz, state.bottle_yaw, view, cam, width, height, obj=bottle)
    hand_parts = [
        _capsule_path(j.origin, j.tip, j.radius, view, cam, width, height)
        for j in sorted(joints, key=depth_tip)
    ]
    over = [
        _capsule_path(j.origin, j.tip, j.radius * 0.92, view, cam, width, height)
        for j in joints if j.name.endswith("_2") or j.name.startswith("thumb")
    ]
    # Same occlusion rule later used by Three.js: sort by shared depth; over after prop
    if hand_depth >= bottle_depth:
        layers.append(bottle_g)
        layers.append('<g id="hand" data-scene-parent="wrist">' + "".join(hand_parts) + "</g>")
        layers.append('<g id="over" data-occlusion="front">' + "".join(over) + "</g>")
    else:
        layers.append('<g id="hand" data-scene-parent="wrist">' + "".join(hand_parts) + "</g>")
        layers.append(bottle_g)
        layers.append('<g id="over" data-occlusion="front">' + "".join(over) + "</g>")

    label = escape(f"{view}  {state.phase}  t={state.t_global:.2f}")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" data-scene-schema="storypipe.scene.shared/0.1-poc">'
        f'<rect width="100%" height="100%" fill="#f7f4ef"/>'
        f'{"".join(layers)}'
        f'<text x="16" y="28" font-family="Menlo,monospace" font-size="14" fill="#302c32">{label}</text>'
        f"</svg>"
    )
