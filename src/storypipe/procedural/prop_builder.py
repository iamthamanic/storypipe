"""Watertight indexed GLB prop builder for grip-first G02c/d & G03 Katulu styling.

Produces single-mesh, single-primitive, watertight (0 boundary edges,
0 non-manifold edges, outward normals) glTF 2.0 GLB assets with both
``TEXCOORD_0`` (seamless UV via welded seam column) and linear ``COLOR_0``
vertex colors so collision geometry (G02) and Katulu material styling (G03)
share byte-identical vertex positions and triangle indices.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Any

import numpy as np

from storypipe.procedural.katulu_proportion import (
    BOTTLE_BODY_HEIGHT_PER_DIAMETER,
    CAP_DIAMETER_PER_DIAMETER,
    CAP_HEIGHT_PER_DIAMETER,
)


def _srgb_hex_to_linear_rgba(hex_color: str) -> tuple[float, float, float, float]:
    s = hex_color.lstrip("#")
    r, g, b = (int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def to_lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (to_lin(r), to_lin(g), to_lin(b), 1.0)


def check_mesh_topology(verts: np.ndarray, faces: np.ndarray, weld_decimals: int = 6) -> dict[str, Any]:
    """Check watertightness, non-manifold edges, and signed volume at 1 um weld."""
    _, ids = np.unique(np.round(verts, weld_decimals), axis=0, return_inverse=True)
    wf = ids[faces]
    # Drop degenerate triangles if any (poles never produce degenerate unless r=0 twice)
    valid = (wf[:, 0] != wf[:, 1]) & (wf[:, 1] != wf[:, 2]) & (wf[:, 2] != wf[:, 0])
    wf_valid = wf[valid]
    edges = np.sort(
        np.concatenate([wf_valid[:, [0, 1]], wf_valid[:, [1, 2]], wf_valid[:, [2, 0]]], axis=0),
        axis=1,
    )
    _, counts = np.unique(edges, axis=0, return_counts=True)
    # Signed volume (positive for outward CCW triangles)
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    signed_vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
    return {
        "vertex_count": int(len(verts)),
        "triangle_count": int(len(faces)),
        "boundary_edges": int(np.sum(counts == 1)),
        "nonmanifold_edges": int(np.sum(counts > 2)),
        "signed_volume_m3": signed_vol,
        "outward_winding": signed_vol > 0.0,
        "watertight": int(np.sum(counts == 1)) == 0 and int(np.sum(counts > 2)) == 0 and signed_vol > 0.0,
    }


def _build_lathe_geometry(
    rings: list[tuple[float, float, str]],
    *,
    segs: int = 48,
    color_fn=None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build closed watertight revolution mesh from (radius, y, region_tag) rings.

    First and last rings must have radius > 0; bottom and top poles are closed
    cleanly at first/last ring's y. Adjacent rings must be distinct so 1 um
    welding never collapses edges.
    """
    if len(rings) < 2:
        raise ValueError("need at least 2 rings")
    y_min = rings[0][1]
    y_max = rings[-1][1]
    span = max(1e-6, y_max - y_min)

    # Compute smooth profile slope normals (dr, dy) -> outward radial/vertical normal
    ring_normals: list[tuple[float, float]] = []
    for k, (rk, yk, _) in enumerate(rings):
        if k == 0:
            r_prev, y_prev = 0.0, yk
            r_next, y_next = rings[1][0], rings[1][1]
        elif k == len(rings) - 1:
            r_prev, y_prev = rings[-2][0], rings[-2][1]
            r_next, y_next = 0.0, yk
        else:
            r_prev, y_prev = rings[k - 1][0], rings[k - 1][1]
            r_next, y_next = rings[k + 1][0], rings[k + 1][1]
        dr = r_next - r_prev
        dy = y_next - y_prev
        # For y increasing upward, outward normal in (r, y) is (dy, -dr)
        nr, ny = dy, -dr
        ln = math.hypot(nr, ny) or 1.0
        ring_normals.append((nr / ln, ny / ln))

    pos: list[list[float]] = []
    nrm: list[list[float]] = []
    uvs: list[list[float]] = []
    cols: list[list[float]] = []
    idx: list[int] = []

    cols_per_ring = segs + 1  # seam column segs duplicates column 0 xyz for clean UVs

    # Bottom pole (index 0)
    pos.append([0.0, y_min, 0.0])
    nrm.append([0.0, -1.0, 0.0])
    uvs.append([0.5, 0.0])
    cols.append(list(_srgb_hex_to_linear_rgba(rings[0][2])))

    ring_starts: list[int] = []
    for rk_idx, (r, y, hex_col) in enumerate(rings):
        ring_starts.append(len(pos))
        nr, ny = ring_normals[rk_idx]
        v_coord = (y - y_min) / span
        for j in range(cols_per_ring):
            ang = 2.0 * math.pi * (j % segs) / segs
            # cos(ang) on X, sin(ang) on Z; +Z front corresponds to ang=pi/2 (u=0.25)
            ca, sa = math.cos(ang), math.sin(ang)
            x, z = r * ca, r * sa
            pos.append([x, y, z])
            nrm.append([nr * ca, ny, nr * sa])
            u_coord = float(j) / float(segs)
            uvs.append([u_coord, v_coord])
            c_hex = color_fn(x, y, z, ang, hex_col) if color_fn else hex_col
            cols.append(list(_srgb_hex_to_linear_rgba(c_hex)))

    # Top pole
    top_pole = len(pos)
    pos.append([0.0, y_max, 0.0])
    nrm.append([0.0, 1.0, 0.0])
    uvs.append([0.5, 1.0])
    cols.append(list(_srgb_hex_to_linear_rgba(rings[-1][2])))

    # Bottom cap fan (outward normal -Y: looking from -Y, CCW is 0 -> j -> j+1? Let's verify:
    # v0=[0,y,0], v1=[r,y,0] (j=0), v2=[0,y,r] (j=segs/4):
    # (v1 - v0) x (v2 - v0) = [r,0,0] x [0,0,r] = [0, -r^2, 0] (-Y!). So (0, j, j+1) has -Y outward normal!)
    r0 = ring_starts[0]
    for j in range(segs):
        idx.extend([0, r0 + j, r0 + j + 1])

    # Side wall quads between ring k and ring k+1 (y_{k+1} >= y_k)
    # Check normal at j=0 (ang=0, x=r, z=0):
    # a = r_k[0] = (r0, y0, 0), b = r_k[1] = (r0, y0, +dz), c = r_{k+1}[0] = (r1, y1, 0)
    # (b - a) x (c - a) = [0, 0, +dz] x [dr, +dy, 0] = [-dz*dy, +dz*dr, 0] -> points INWARD!
    # So outward CCW is (a, c, b) = (r_k[j], r_{k+1}[j], r_k[j+1]) and (r_{k+1}[j], r_{k+1}[j+1], r_k[j+1])!
    for k in range(len(rings) - 1):
        ra = ring_starts[k]
        rb = ring_starts[k + 1]
        for j in range(segs):
            a0, a1 = ra + j, ra + j + 1
            b0, b1 = rb + j, rb + j + 1
            idx.extend([a0, b0, a1, b0, b1, a1])

    # Top cap fan (outward normal +Y):
    # (v_top - v1) x (v2 - v1) -> at j=0, v1=[r,y,0], v2=[0,y,r], v_top=[0,y,0]:
    # (v1 - v_top) x (v2 - v_top) = [r,0,0] x [0,0,r] = [0, -r^2, 0] (-Y)
    # So (top_pole, j+1, j) has +Y outward normal!
    rl = ring_starts[-1]
    for j in range(segs):
        idx.extend([top_pole, rl + j + 1, rl + j])

    pos_f = np.asarray(pos, dtype=np.float32)
    nrm_f = np.asarray(nrm, dtype=np.float32)
    nn = np.linalg.norm(nrm_f, axis=1, keepdims=True)
    nn[nn < 1e-8] = 1.0
    nrm_f = (nrm_f / nn).astype(np.float32)
    uv_f = np.asarray(uvs, dtype=np.float32)
    col_f = np.asarray(cols, dtype=np.float32)
    idx_u = np.asarray(idx, dtype=np.uint16)
    return pos_f, nrm_f, uv_f, col_f, idx_u


def _write_single_mesh_glb(
    path: Path,
    *,
    name: str,
    pos_f: np.ndarray,
    nrm_f: np.ndarray,
    uv_f: np.ndarray,
    col_f: np.ndarray,
    idx_u: np.ndarray,
    generator: str = "storypipe-prop-builder/1.0",
) -> None:
    pos_b = pos_f.tobytes()
    nrm_b = nrm_f.tobytes()
    uv_b = uv_f.tobytes()
    col_b = col_f.tobytes()
    idx_b = idx_u.tobytes()

    off0 = 0
    off1 = len(pos_b)
    off2 = off1 + len(nrm_b)
    off3 = off2 + len(uv_b)
    off4 = off3 + len(col_b)
    blob = pos_b + nrm_b + uv_b + col_b + idx_b
    pad = (4 - (len(blob) % 4)) % 4
    blob = blob + b"\x00" * pad

    gltf = {
        "asset": {"version": "2.0", "generator": generator},
        "scenes": [{"nodes": [0]}],
        "scene": 0,
        "nodes": [{"mesh": 0, "name": name}],
        "meshes": [
            {
                "name": name,
                "primitives": [
                    {
                        "attributes": {
                            "POSITION": 0,
                            "NORMAL": 1,
                            "TEXCOORD_0": 2,
                            "COLOR_0": 3,
                        },
                        "indices": 4,
                        "mode": 4,
                    }
                ],
            }
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(pos_f),
                "type": "VEC3",
                "max": pos_f.max(0).tolist(),
                "min": pos_f.min(0).tolist(),
            },
            {"bufferView": 1, "componentType": 5126, "count": len(nrm_f), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5126, "count": len(uv_f), "type": "VEC2"},
            {"bufferView": 3, "componentType": 5126, "count": len(col_f), "type": "VEC4"},
            {"bufferView": 4, "componentType": 5123, "count": len(idx_u), "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": off0, "byteLength": len(pos_b), "target": 34962},
            {"buffer": 0, "byteOffset": off1, "byteLength": len(nrm_b), "target": 34962},
            {"buffer": 0, "byteOffset": off2, "byteLength": len(uv_b), "target": 34962},
            {"buffer": 0, "byteOffset": off3, "byteLength": len(col_b), "target": 34962},
            {"buffer": 0, "byteOffset": off4, "byteLength": len(idx_b), "target": 34963},
        ],
        "buffers": [{"byteLength": len(blob)}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    json_bytes = json_bytes + b" " * json_pad

    glb = bytearray()
    glb += struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(json_bytes) + 8 + len(blob))
    glb += struct.pack("<I4s", len(json_bytes), b"JSON")
    glb += json_bytes
    glb += struct.pack("<I4s", len(blob), b"BIN\x00")
    glb += blob
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(glb))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_watertight_medicine_bottle(
    path: Path,
    *,
    body_d_mm: float,
    measure: dict | None = None,
    segs: int = 48,
    body_y_range: tuple[float, float] | None = None,
    cap_diameter_per_d: float | None = None,
    cap_height_per_d: float | None = None,
) -> dict[str, Any]:
    """Build watertight Katulu medicine bottle GLB with conical shoulder, neck, cap, and label/cross colors."""
    d_m = float(body_d_mm) / 1000.0
    body_r = 0.5 * d_m
    if body_y_range is not None:
        y_bot, y_top_body = float(body_y_range[0]), float(body_y_range[1])
        body_h = y_top_body - y_bot
    else:
        body_h = BOTTLE_BODY_HEIGHT_PER_DIAMETER * d_m
        y_bot = -0.5 * body_h
        y_top_body = 0.5 * body_h
    shoulder_h = 0.20 * d_m
    neck_r = 0.50 * body_r
    neck_h = 0.13 * d_m
    # Issue #7: cap is 0.83 D across and 0.38 D tall. cap_r uses body radius,
    # so 0.83 * body_r is a cap diameter of 0.83 D.
    cap_d_ratio = CAP_DIAMETER_PER_DIAMETER if cap_diameter_per_d is None else float(cap_diameter_per_d)
    cap_h_ratio = CAP_HEIGHT_PER_DIAMETER if cap_height_per_d is None else float(cap_height_per_d)
    cap_r = cap_d_ratio * body_r
    cap_h = cap_h_ratio * d_m

    y_sh1 = y_top_body + shoulder_h
    y_neck1 = y_sh1 + neck_h
    y_cap1 = y_neck1 + cap_h

    amber = "#c98e4d"
    cap_col = "#ede5d7"
    label_col = "#f3eddf"
    cross_col = "#ab4545"

    # Keep ring offsets >= 0.3 mm so 1 um vertex weld never collapses adjacent rings.
    rings: list[tuple[float, float, str]] = [
        (body_r * 0.90, y_bot, amber),
        (body_r, y_bot + 0.002, amber),
        (body_r, y_bot + 0.25 * body_h, amber),
        (body_r, y_bot + 0.32 * body_h, label_col),
        (body_r, y_bot + 0.50 * body_h, label_col),
        (body_r, y_bot + 0.68 * body_h, label_col),
        (body_r, y_bot + 0.76 * body_h, amber),
        (body_r, y_top_body, amber),
        # Conical shoulder (genuine frustum taper + subtle fillet)
        (0.82 * body_r + 0.18 * neck_r, y_top_body + 0.28 * shoulder_h, amber),
        (0.45 * body_r + 0.55 * neck_r, y_top_body + 0.72 * shoulder_h, amber),
        (neck_r, y_sh1, amber),
        (neck_r, y_neck1, amber),
        # Cap lip & screw cap
        (cap_r, y_neck1 + 0.001, cap_col),
        (cap_r, y_cap1 - 0.002, cap_col),
        (cap_r * 0.92, y_cap1, cap_col),
    ]

    def color_fn(x: float, y: float, z: float, ang: float, base_hex: str) -> str:
        # Paint front (+Z) label and red cross onto body vertex colors as fallback.
        if base_hex == label_col and z > 0.25 * body_r:
            rel_y = (y - y_bot) / body_h
            az = abs(math.atan2(x, z))
            if (az < 0.14 and 0.38 <= rel_y <= 0.62) or (az < 0.34 and 0.46 <= rel_y <= 0.54):
                return cross_col
            return label_col
        if base_hex == label_col:
            return amber
        return base_hex

    pos_f, nrm_f, uv_f, col_f, idx_u = _build_lathe_geometry(rings, segs=segs, color_fn=color_fn)
    topo = check_mesh_topology(pos_f.astype(float), idx_u.reshape(-1, 3).astype(int))
    if not topo["watertight"]:
        raise RuntimeError(f"medicine bottle not watertight: {topo}")

    _write_single_mesh_glb(
        path,
        name="medicine_bottle_cup_retarget",
        pos_f=pos_f,
        nrm_f=nrm_f,
        uv_f=uv_f,
        col_f=col_f,
        idx_u=idx_u,
    )

    total_h = y_cap1 - y_bot
    spec: dict[str, Any] = {
        "schema": "g02b.prop_manifest/2",
        "status": "KANDIDAT",
        "asset_id": "medicine_bottle_cup_retarget",
        "file": path.name,
        "sha256": _sha256_file(path),
        "units": "m",
        "body_diameter_mm": round(float(body_d_mm), 2),
        "body_radius_m": round(body_r, 6),
        "body_straight_height_m": round(body_h, 6),
        "shoulder_height_m": round(shoulder_h, 6),
        "neck_diameter_mm": round(2.0 * neck_r * 1000.0, 2),
        "neck_height_m": round(neck_h, 6),
        "cap_diameter_mm": round(2.0 * cap_r * 1000.0, 2),
        "cap_height_m": round(cap_h, 6),
        "total_height_m": round(total_h, 6),
        "total_height_mm": round(total_h * 1000.0, 2),
        "local_y_min_m": round(y_bot, 6),
        "local_y_max_m": round(y_cap1, 6),
        "topology": topo,
        "grip_zone": {
            "shape": "cylinder",
            "diameter_mm": round(float(body_d_mm), 2),
            "height_mm": round(body_h * 1000.0, 2),
            "y_range_m": [round(y_bot, 6), round(y_top_body, 6)],
            "axis": "Y",
            "note": "Grip zone matches measured target Cup inscribed cylinder; zero geometry change for G03.",
        },
        "silhouette": "cylinder body, conical shoulder, narrow neck, screw cap — medicine bottle",
        "historical_46mm_fixture": "unchanged; this is a separate grip-first asset id",
    }
    if measure:
        spec["derived_from_measure"] = {
            "right_d_mm": (measure.get("right") or {}).get("inscribed_diameter_mm"),
            "left_d_mm": (measure.get("left") or {}).get("inscribed_diameter_mm"),
            "chosen_d_mm": round(float(body_d_mm), 2),
            "choice_rule": "mean(L,R) inscribed diameter at thr=270; bottle adapts to grip",
        }
    return spec


def build_watertight_reagent_flask(
    path: Path,
    *,
    grip_d_mm: float,
    grip_height_mm: float | None = None,
    segs: int = 48,
    body_y_range: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Build 2nd reuse prop (flared-base lab reagent flask) with IDENTICAL grip zone."""
    d_m = float(grip_d_mm) / 1000.0
    grip_r = 0.5 * d_m
    if body_y_range is not None:
        y_g0, y_g1 = float(body_y_range[0]), float(body_y_range[1])
        grip_h = y_g1 - y_g0
    else:
        grip_h = (float(grip_height_mm) / 1000.0) if grip_height_mm else (1.422 * d_m)
        y_g0 = -0.5 * grip_h
        y_g1 = 0.5 * grip_h
    base_r = 1.32 * grip_r
    base_h = 0.22 * d_m
    rim_r = 1.22 * grip_r
    collar_h = 0.30 * d_m

    y_bot = y_g0 - base_h
    y_top = y_g1 + collar_h

    glass = "#6d8b99"
    rim = "#d8e4ea"
    band = "#f3eddf"

    rings: list[tuple[float, float, str]] = [
        (base_r * 0.94, y_bot, glass),
        (base_r, y_bot + 0.004, glass),
        (base_r * 0.96, y_bot + 0.35 * base_h, glass),
        (grip_r, y_g0, glass),
        (grip_r, y_g0 + 0.35 * grip_h, band),
        (grip_r, y_g0 + 0.65 * grip_h, band),
        (grip_r, y_g1, glass),
        (rim_r * 0.92, y_g1 + 0.45 * collar_h, rim),
        (rim_r, y_top - 0.004, rim),
        (rim_r * 0.88, y_top, rim),
    ]

    pos_f, nrm_f, uv_f, col_f, idx_u = _build_lathe_geometry(rings, segs=segs)
    topo = check_mesh_topology(pos_f.astype(float), idx_u.reshape(-1, 3).astype(int))
    if not topo["watertight"]:
        raise RuntimeError(f"reagent flask not watertight: {topo}")

    _write_single_mesh_glb(
        path,
        name="lab_reagent_cup_retarget",
        pos_f=pos_f,
        nrm_f=nrm_f,
        uv_f=uv_f,
        col_f=col_f,
        idx_u=idx_u,
    )

    total_h = y_top - y_bot
    return {
        "schema": "g02b.prop_manifest/2",
        "status": "KANDIDAT",
        "asset_id": "lab_reagent_cup_retarget",
        "file": path.name,
        "sha256": _sha256_file(path),
        "units": "m",
        "body_diameter_mm": round(float(grip_d_mm), 2),
        "body_radius_m": round(grip_r, 6),
        "body_straight_height_m": round(grip_h, 6),
        "total_height_m": round(total_h, 6),
        "total_height_mm": round(total_h * 1000.0, 2),
        "local_y_min_m": round(y_bot, 6),
        "local_y_max_m": round(y_top, 6),
        "topology": topo,
        "grip_zone": {
            "shape": "cylinder",
            "diameter_mm": round(float(grip_d_mm), 2),
            "height_mm": round(grip_h * 1000.0, 2),
            "y_range_m": [round(y_g0, 6), round(y_g1, 6)],
            "axis": "Y",
            "note": "Reuse proof prop: flared base + rim collar outside identical cylindrical grip zone.",
        },
        "silhouette": "flared reagent base, cylindrical grip waist, pouring collar rim",
    }
