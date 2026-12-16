"""Issue #17 — continuous sleeve hose geometry (cleanroom, no produce)."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

from storypipe import rigmotion as rm
from storypipe.cel.sleeve_hose import paint_sleeve_hose_limb, polygon_area, sleeve_hose_polygon
from storypipe.svgsafe import tag


def test_sleeve_hose_executive_front_left():
    poly = sleeve_hose_polygon((120, 180), (95, 230), (88, 275), 8.8, 6.7)
    closed = math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 25.0
    assert len(poly) >= 18
    assert polygon_area(poly) > 80.0
    assert closed


def test_sleeve_hose_corpulent_3q_right():
    poly = sleeve_hose_polygon((200, 175), (215, 225), (220, 270), 10.2, 7.8)
    closed = math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 25.0
    assert len(poly) >= 18
    assert polygon_area(poly) > 80.0
    assert closed


def test_compose_apply_pose_wires_cel_sleeve_hose_opt_in():
    """Renderer hook: limb skeleton.cel_sleeve_hose replaces stroke paths (Katulu rigs unchanged)."""
    ns = "http://www.w3.org/2000/svg"
    body = (
        f'<g xmlns="{ns}" id="pfx_left_arm">'
        '<path d="M100 190 L85 232 L90 274" stroke="#000" stroke-width="30" fill="none"/>'
        '<path d="M100 190 L85 232 L90 274" stroke="#666" stroke-width="24" fill="none"/>'
        "</g>"
    )
    g = ET.fromstring(body)
    el = g
    rm._rewrite_limb(el, -30.0, 15.0)
    rig = {
        "ground": [150, 434],
        "skeleton": {
            "hip": [150, 285],
            "neck": [150, 175],
            "limbs": {
                "left_arm": {
                    "hand": "left_hand",
                    "cel_sleeve_hose": {"w_sh": 8.8, "w_wr": 6.7, "fill": "#556e76", "stroke": "#302c32"},
                }
            },
        },
    }
    mot = {"torso": 0, "head": 0, "dx": 0, "dy": 0, "scale": 1, "sx": 1, "sy": 1}
    rm.apply_pose(g, "pfx", rig, "front", {"limbs": {"left_arm": {"shoulder": -30, "elbow": 15}}}, mot, {}, None)
    paths = list(el.iter(tag("path")))
    assert len(paths) == 1
    hose = paths[0]
    assert hose.get("data-cel") == "sleeve_hose"
    assert hose.get("fill") == "#556e76"
    assert hose.get("d", "").rstrip().endswith("Z")


def test_puppet_compose_opt_in_cel_sleeve_hose(project):
    """Pilot fixture rig: opt-in hose in composed SVG (katulu_hd production path unchanged)."""
    import json

    from storypipe.compose import camera, compose_svg
    from test_v03 import _ctx, _shot, _state, add_puppet

    root = project
    add_puppet(root)
    m = json.loads((root / "library" / "manifest.json").read_text())
    m["rigs"]["puppet"]["skeleton"]["limbs"]["left_arm"]["cel_sleeve_hose"] = True
    m["rigs"]["puppet"].setdefault("cel", {})["sleeve_hose_defaults"] = {
        "fill": "#556e76",
        "stroke": "#302c32",
        "stroke_width": 2.5,
    }
    (root / "library" / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    from storypipe.library import Library

    Library(root / "library").write_index()
    p, lib = _ctx(root)
    shot = _shot()
    st = _state(pose={"from": "neutral", "to": "point_up", "w": 1.0})
    svg = compose_svg(shot, st, camera(shot, p, lib), p, lib, None).decode()
    assert 'data-cel="sleeve_hose"' in svg
    assert 'id="cel_sleeve_hose"' in svg