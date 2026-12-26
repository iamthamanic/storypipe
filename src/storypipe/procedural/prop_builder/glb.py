"""Color conversion, manifold topology check, lathe mesh, and GLB writer."""
from __future__ import annotations

import json
import math
import numpy as np
import struct
from pathlib import Path
from typing import Any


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


from ...util import sha_file

_sha256_file = sha_file
