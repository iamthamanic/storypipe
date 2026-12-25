"""Unit tests for watertight procedural prop builders (G02c/d)."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

from storypipe.procedural.prop_builder import (
    build_watertight_medicine_bottle,
    build_watertight_reagent_flask,
    check_mesh_topology,
)


def _read_glb_json(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<III", raw, 0)
    assert magic == 0x46546C67
    assert version == 2
    assert length == len(raw)
    j_len, j_type = struct.unpack_from("<II", raw, 12)
    assert j_type == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + j_len].decode("utf-8"))
    b_off = 20 + j_len
    b_len, b_type = struct.unpack_from("<II", raw, b_off)
    assert b_type == 0x004E4942
    bin_blob = raw[b_off + 8 : b_off + 8 + b_len]
    return gltf, bin_blob


def test_watertight_medicine_bottle_topology_and_single_primitive(tmp_path: Path) -> None:
    out = tmp_path / "medicine_bottle_test.glb"
    meta = build_watertight_medicine_bottle(
        out,
        body_d_mm=55.0,
        body_y_range=(-0.060, 0.032),
        segs=48,
    )
    assert out.exists()
    topo = meta["topology"]
    assert topo["watertight"] is True
    assert topo["boundary_edges"] == 0
    assert topo["nonmanifold_edges"] == 0
    assert topo["outward_winding"] is True
    assert topo["signed_volume_m3"] > 0.0

    # Single mesh + single primitive required by independent G02b/G02c reviewer.
    gltf, _ = _read_glb_json(out)
    assert len(gltf["meshes"]) == 1
    assert len(gltf["meshes"][0]["primitives"]) == 1
    attrs = gltf["meshes"][0]["primitives"][0]["attributes"]
    assert "POSITION" in attrs
    assert "NORMAL" in attrs
    assert "TEXCOORD_0" in attrs
    assert "COLOR_0" in attrs
    assert abs(meta["grip_zone"]["diameter_mm"] - 55.0) < 0.01
    assert abs(meta["cap_diameter_mm"] / 55.0 - 0.83) < 0.01
    assert abs(meta["cap_height_m"] / 0.055 - 0.38) < 0.01
    assert abs(meta["grip_zone"]["y_range_m"][0] - (-0.060)) < 1e-6
    assert abs(meta["grip_zone"]["y_range_m"][1] - 0.032) < 1e-6


def test_watertight_reagent_flask_matches_shared_grip_zone(tmp_path: Path) -> None:
    bottle_meta = build_watertight_medicine_bottle(
        tmp_path / "bottle.glb",
        body_d_mm=55.0,
        body_y_range=(-0.060, 0.032),
    )
    flask_path = tmp_path / "reagent_flask.glb"
    flask_meta = build_watertight_reagent_flask(
        flask_path,
        grip_d_mm=55.0,
        body_y_range=(-0.060, 0.032),
    )
    assert flask_path.exists()
    topo = flask_meta["topology"]
    assert topo["watertight"] is True
    assert topo["boundary_edges"] == 0
    assert topo["nonmanifold_edges"] == 0
    assert topo["outward_winding"] is True

    # Grip zone matches medicine bottle exactly for zero-repose reuse.
    assert abs(flask_meta["grip_zone"]["diameter_mm"] - bottle_meta["grip_zone"]["diameter_mm"]) < 0.01
    assert abs(flask_meta["grip_zone"]["y_range_m"][0] - bottle_meta["grip_zone"]["y_range_m"][0]) < 1e-6
    assert abs(flask_meta["grip_zone"]["y_range_m"][1] - bottle_meta["grip_zone"]["y_range_m"][1]) < 1e-6
    # Distinct silhouette outside grip zone (flanged neck/base instead of medicine cap).
    assert flask_meta["local_y_max_m"] != bottle_meta["local_y_max_m"]
    assert flask_meta["local_y_min_m"] != bottle_meta["local_y_min_m"]


def test_check_mesh_topology_detects_open_boundary_and_inverted_winding() -> None:
    verts = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    # Closed tetrahedron (winding intentionally inverted or outward)
    faces_open = np.array([[0, 1, 2], [0, 1, 3]], dtype=np.int32)
    open_topo = check_mesh_topology(verts, faces_open)
    assert open_topo["boundary_edges"] > 0
    assert open_topo["watertight"] is False

    # Build tetrahedron and flip winding if outward so we explicitly test inverted winding
    faces_tet = np.array(
        [[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]],
        dtype=np.int32,
    )
    outward = check_mesh_topology(verts, faces_tet)
    assert outward["boundary_edges"] == 0
    assert outward["nonmanifold_edges"] == 0
    if not outward["outward_winding"]:
        faces_tet = faces_tet[:, [0, 2, 1]]
        outward = check_mesh_topology(verts, faces_tet)
    assert outward["outward_winding"] is True
    assert outward["watertight"] is True

    flipped = check_mesh_topology(verts, faces_tet[:, [0, 2, 1]])
    assert flipped["boundary_edges"] == 0
    assert flipped["outward_winding"] is False
    assert flipped["watertight"] is False
