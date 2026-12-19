#!/usr/bin/env python3
"""G02b pipeline: Cup → WebXR retarget, skin measure, bottle, render jobs.

Private evidence outputs go under --out (default ~/storypipe-private/.../g02b_work).
Engine code lives in storypipe.procedural.retarget_godot_webxr.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore", category=UserWarning)

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from storypipe.procedural.prop_builder import (  # noqa: E402
    build_watertight_medicine_bottle,
    build_watertight_reagent_flask,
)
from storypipe.procedural.retarget_godot_webxr import (  # noqa: E402
    _mat_to_q,
    _q_to_mat,
    load_mapping_pairs,
    retarget_pose,
    write_pose,
)

CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
RES = 0.0005  # 0.5 mm raster for tunnel measure


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_glb(path: Path):
    raw = path.read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    j = json.loads(raw[20 : 20 + n])
    off = 20 + n
    ln = struct.unpack_from("<I", raw, off)[0]
    return j, [raw[off + 8 : off + 8 + ln]]


def acc(j, bufs, i):
    a = j["accessors"][i]
    bv = j["bufferViews"][a["bufferView"]]
    dt = CT[a["componentType"]]
    n = NC[a["type"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    cnt = a["count"]
    item = np.dtype(dt).itemsize * n
    stride = bv.get("byteStride", item)
    raw = bufs[bv["buffer"]]
    if stride == item:
        arr = np.frombuffer(raw, dtype=dt, count=cnt * n, offset=start).reshape(cnt, n)
    else:
        arr = np.stack(
            [np.frombuffer(raw, dtype=dt, count=n, offset=start + k * stride) for k in range(cnt)]
        )
    if a.get("normalized"):
        arr = arr.astype(np.float64) / np.iinfo(dt).max
    return arr.astype(np.float64) if dt == np.float32 or a.get("normalized") else arr


def qmat(q):
    x, y, z, w = q
    n = np.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def trs(node, rot=None):
    m = np.eye(4)
    s = np.array(node.get("scale", [1, 1, 1]), float)
    r = rot if rot is not None else node.get("rotation", [0, 0, 0, 1])
    m[:3, :3] = qmat(r) * s
    m[:3, 3] = node.get("translation", [0, 0, 0])
    return m


class SkinnedHand:
    def __init__(self, path: Path):
        self.path = path
        self.j, self.bufs = load_glb(path)
        self.nodes = self.j["nodes"]
        self.par = {}
        for i, n in enumerate(self.nodes):
            for c in n.get("children", []):
                self.par[c] = i
        self.name = {n.get("name"): i for i, n in enumerate(self.nodes) if n.get("name")}
        sk = self.j["skins"][0]
        self.joints = sk["joints"]
        self.ibm = acc(self.j, self.bufs, sk["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        mi = [i for i, n in enumerate(self.nodes) if "mesh" in n][0]
        prim = self.j["meshes"][self.nodes[mi]["mesh"]]["primitives"][0]
        self.pos = acc(self.j, self.bufs, prim["attributes"]["POSITION"])
        self.J = acc(self.j, self.bufs, prim["attributes"]["JOINTS_0"]).astype(int)
        self.W = acc(self.j, self.bufs, prim["attributes"]["WEIGHTS_0"])
        self.idx = (
            acc(self.j, self.bufs, prim["indices"]).reshape(-1, 3).astype(int)
            if "indices" in prim
            else None
        )

    def skin(self, pose_locals: dict[str, dict] | None = None):
        """pose_locals: name -> {rotation:[xyzw], translation:[xyz]} overrides."""
        pose_locals = pose_locals or {}
        Wm = {}

        def w(i):
            if i in Wm:
                return Wm[i]
            n = self.nodes[i]
            name = n.get("name")
            if name and name in pose_locals:
                pl = pose_locals[name]
                nn = dict(n)
                if "rotation" in pl:
                    nn["rotation"] = pl["rotation"]
                if "translation" in pl:
                    nn["translation"] = pl["translation"]
                m = trs(nn)
            else:
                m = trs(n)
            if i in self.par:
                m = w(self.par[i]) @ m
            Wm[i] = m
            return m

        for i in range(len(self.nodes)):
            w(i)
        M = np.stack([Wm[jn] @ self.ibm[k] for k, jn in enumerate(self.joints)])
        P = np.c_[self.pos, np.ones(len(self.pos))]
        out = np.zeros((len(P), 4))
        for c in range(4):
            out += self.W[:, c : c + 1] * np.einsum("nij,nj->ni", M[self.J[:, c]], P)
        return out[:, :3], Wm


def rot_axis(axis, ang):
    axis = axis / np.linalg.norm(axis)
    K = np.array(
        [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]],
        dtype=float,
    )
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * (K @ K)


def tunnel(V, F, a, thr_list=(270, 300)):
    from PIL import Image, ImageDraw
    from scipy.ndimage import distance_transform_edt

    a = a / np.linalg.norm(a)
    t = np.array([0, 0, 1.0]) if abs(a[2]) < 0.9 else np.array([1.0, 0, 0])
    e1 = np.cross(a, t)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(a, e1)
    P = np.c_[V @ e1, V @ e2]
    mn = P.min(0) - 0.01
    sz = ((P.max(0) + 0.01 - mn) / RES).astype(int) + 1
    im = Image.new("L", (int(sz[0]), int(sz[1])), 0)
    dr = ImageDraw.Draw(im)
    Q = (P - mn) / RES
    for tri in F:
        dr.polygon([tuple(Q[k]) for k in tri], fill=255)
    M = np.array(im) > 0
    D = distance_transform_edt(~M) * RES
    ys, xs = np.nonzero(~M)
    r = D[ys, xs]
    keep = r >= 0.005  # >= 10 mm inscribed diameter; skips sub-5mm noise
    ys, xs, r = ys[keep], xs[keep], r[keep]
    o = np.argsort(-r)
    ys, xs, r = ys[o], xs[o], r[o]
    ang = np.radians(np.arange(0, 360, 5))
    res = {}
    todo = list(thr_list)
    for k0 in range(0, min(len(r), 60000), 500):
        y = ys[k0 : k0 + 500]
        x = xs[k0 : k0 + 500]
        rr = r[k0 : k0 + 500]
        L = rr + np.maximum(0.008, 0.5 * rr)
        hit = np.zeros((len(y), len(ang)), bool)
        for s in np.arange(0, 1.0001, 0.02):
            dist = (rr + (L - rr) * s)[:, None]
            px = (x[:, None] + np.cos(ang)[None] * dist / RES).astype(int)
            py = (y[:, None] + np.sin(ang)[None] * dist / RES).astype(int)
            ok = (px >= 0) & (py >= 0) & (px < M.shape[1]) & (py < M.shape[0])
            v = np.zeros_like(ok)
            v[ok] = M[py[ok], px[ok]]
            hit |= v
        enc = hit.sum(1) * 5
        for thr in list(todo):
            i = np.nonzero(enc >= thr)[0]
            if len(i):
                i = i[0]
                c2 = np.array([x[i], y[i]]) * RES + mn
                res[thr] = {
                    "d_mm": round(2 * rr[i] * 1000, 2),
                    "enclosure_deg": int(enc[i]),
                    "center": (c2[0] * e1 + c2[1] * e2).tolist(),
                }
                todo.remove(thr)
        if not todo:
            break
    for thr in todo:
        res[thr] = None
    return res


def search_tunnel(V, F, a0, thr=270, span=30, step=10):
    best = None
    perp1 = np.cross(a0, [0, 0, 1.0])
    n = np.linalg.norm(perp1)
    if n < 1e-9:
        perp1 = np.cross(a0, [1.0, 0, 0])
        n = np.linalg.norm(perp1)
    perp1 /= n
    perp2 = np.cross(a0, perp1)
    progress = os.environ.get("STORYPIPE_FREEZE_PROGRESS") == "1"
    n_axis = 0
    for t1 in np.arange(-span, span + 0.1, step):
        for t2 in np.arange(-span, span + 0.1, step):
            n_axis += 1
            if progress and (n_axis == 1 or n_axis % 5 == 0):
                print(
                    f"[g02cd_freeze] tunnel thr={thr} span={span} axis={n_axis} t=({float(t1):.0f},{float(t2):.0f})",
                    flush=True,
                )
            a = rot_axis(perp2, np.radians(t2)) @ rot_axis(perp1, np.radians(t1)) @ a0
            res = tunnel(V, F, a, (thr,))
            if res[thr] and (best is None or res[thr]["d_mm"] > best[0]["d_mm"]):
                best = (res[thr], a, (float(t1), float(t2)))
    return best


def measure_grip(hand: SkinnedHand, pose: dict, side: str) -> dict:
    locals_pose = {
        b["name"]: {"rotation": b["quaternion"], "translation": b["position"]}
        for b in pose["bones"]
        if "quaternion" in b and "position" in b
    }
    V, Wm = hand.skin(locals_pose)
    F = hand.idx
    jn = lambda name: Wm[hand.name[name]][:3, 3]
    a0 = jn("index-finger-phalanx-proximal") - jn("pinky-finger-phalanx-proximal")
    a0 = a0 / np.linalg.norm(a0)
    out = {
        "schema": "g02b.grip_measure/1",
        "side": side,
        "method": (
            "Max inscribed cylinder through LBS-skinned WebXR mesh (all triangles). "
            "Project to plane ⊥ axis, 0.5 mm raster, distance transform; enclosure = "
            "5° rays hitting skin within r+max(8mm,0.5r). Axis search from knuckle line "
            "index-proximal→pinky-proximal ±30°/15° then refine ±5°/5°. Primary thr=270°."
        ),
        "hand_glb": str(hand.path.name),
        "hand_sha256": sha256_file(hand.path),
        "thresholds": {},
    }
    for thr in (270, 300):
        bs = search_tunnel(V, F, a0, thr, 30, 15)
        if bs:
            bs2 = search_tunnel(V, F, bs[1], thr, 5, 5)
            if bs2 and bs2[0]["d_mm"] >= bs[0]["d_mm"]:
                bs = bs2
            tilt = float(np.degrees(np.arccos(min(1.0, abs(float(bs[1] @ a0))))))
            out["thresholds"][str(thr)] = {
                "d_mm": bs[0]["d_mm"],
                "enclosure_deg": bs[0]["enclosure_deg"],
                "axis": bs[1].tolist(),
                "center_on_axis": bs[0]["center"],
                "tilt_vs_knuckle_deg": round(tilt, 2),
            }
        else:
            out["thresholds"][str(thr)] = None
    primary = out["thresholds"].get("270") or out["thresholds"].get("300")
    out["inscribed_diameter_mm"] = primary["d_mm"] if primary else None
    out["enclosure_deg"] = primary["enclosure_deg"] if primary else None
    out["axis"] = primary["axis"] if primary else None
    out["center_on_axis"] = primary["center_on_axis"] if primary else None
    # usable band along axis near skin
    if primary:
        a = np.array(primary["axis"])
        c = np.array(primary["center_on_axis"])
        r = primary["d_mm"] / 2000.0
        rel = V - c
        along = rel @ a
        radial = np.linalg.norm(rel - np.outer(along, a), axis=1)
        gap = (radial - r) * 1000
        band = gap <= 3.0
        out["usable_contact_band_length_mm"] = (
            round(float(along[band].max() - along[band].min()) * 1000, 1) if band.any() else 0.0
        )
    return out


def _cylinder_mesh(radius, y0, y1, segs=32, y_flip=False):
    """Return positions, normals, indices for a Y-axis cylinder (open ends)."""
    pos = []
    nrm = []
    idx = []
    for i in range(segs):
        a0 = 2 * np.pi * i / segs
        a1 = 2 * np.pi * (i + 1) / segs
        c0, s0 = np.cos(a0), np.sin(a0)
        c1, s1 = np.cos(a1), np.sin(a1)
        base = len(pos)
        pos.extend(
            [
                [radius * c0, y0, radius * s0],
                [radius * c1, y0, radius * s1],
                [radius * c1, y1, radius * s1],
                [radius * c0, y1, radius * s0],
            ]
        )
        nrm.extend([[c0, 0, s0], [c1, 0, s1], [c1, 0, s1], [c0, 0, s0]])
        if y_flip:
            idx.extend([base, base + 3, base + 2, base, base + 2, base + 1])
        else:
            idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return pos, nrm, idx


def _disk_mesh(radius, y, segs=32, up=True):
    pos = [[0.0, y, 0.0]]
    nrm = [[0.0, 1.0 if up else -1.0, 0.0]]
    idx = []
    for i in range(segs):
        a = 2 * np.pi * i / segs
        pos.append([radius * np.cos(a), y, radius * np.sin(a)])
        nrm.append([0.0, 1.0 if up else -1.0, 0.0])
    for i in range(segs):
        i1 = 1 + i
        i2 = 1 + ((i + 1) % segs)
        if up:
            idx.extend([0, i1, i2])
        else:
            idx.extend([0, i2, i1])
    return pos, nrm, idx


def build_medicine_bottle_glb(path: Path, *, body_d_mm: float, measure: dict) -> dict:
    """Author a watertight medicine bottle whose body Ø matches measured grip opening."""
    return build_watertight_medicine_bottle(path, body_d_mm=body_d_mm, measure=measure)


def _mat4_col_major(m: np.ndarray) -> list[float]:
    return [float(x) for x in np.asarray(m, dtype=float).reshape(4, 4).T.reshape(16)]


def compute_wrist_oih(hand: SkinnedHand, pose: dict, measure: dict) -> tuple[dict, np.ndarray]:
    """Compute exact wrist-frame objectInHandBone from measured grip tunnel."""
    if not measure.get("axis") or not measure.get("center_on_axis"):
        return pose, np.eye(4)
    locals_pose = {
        b["name"]: {"rotation": b["quaternion"], "translation": b["position"]}
        for b in pose["bones"]
        if "quaternion" in b and "position" in b
    }
    _, Wm = hand.skin(locals_pose)
    m_wrist = Wm[hand.name["wrist"]]
    p_idx = Wm[hand.name["index-finger-phalanx-proximal"]][:3, 3]
    p_pky = Wm[hand.name["pinky-finger-phalanx-proximal"]][:3, 3]
    p_mid = Wm[hand.name["middle-finger-phalanx-proximal"]][:3, 3]
    p_w = m_wrist[:3, 3]
    p_thumb = Wm[hand.name["thumb-tip"]][:3, 3]

    y_prop = np.asarray(measure["axis"], dtype=float)
    y_prop /= np.linalg.norm(y_prop) or 1.0
    if float(y_prop @ (p_idx - p_pky)) < 0.0:
        y_prop = -y_prop

    # Choose +Z (label front) pointing out toward the thumb/opening side of the C-grip
    distal = p_mid - p_w
    z_cand = p_thumb - p_mid
    z_cand = z_cand - float(z_cand @ y_prop) * y_prop
    if float(np.linalg.norm(z_cand)) < 1e-6:
        z_cand = np.cross(y_prop, distal)
    z_prop = z_cand / (float(np.linalg.norm(z_cand)) or 1.0)
    x_prop = np.cross(y_prop, z_prop)
    x_prop /= float(np.linalg.norm(x_prop)) or 1.0
    z_prop = np.cross(x_prop, y_prop)
    z_prop /= float(np.linalg.norm(z_prop)) or 1.0

    c_model = np.asarray(measure["center_on_axis"], dtype=float)
    m_model_prop = np.eye(4)
    m_model_prop[:3, :3] = np.column_stack([x_prop, y_prop, z_prop])
    m_model_prop[:3, 3] = c_model

    m_wrist_prop = np.linalg.inv(m_wrist) @ m_model_prop
    q_oih = _mat_to_q(m_wrist_prop[:3, :3])

    pose = json.loads(json.dumps(pose))
    pose["objectInHandBone"] = {
        "position": [float(x) for x in m_wrist_prop[:3, 3]],
        "quaternion": [float(x) for x in q_oih],
        "scale": [1, 1, 1],
        "note": "exact wrist-local transform from measured LBS tunnel",
    }
    return pose, m_wrist_prop


def write_render_job(
    path: Path,
    *,
    side: str,
    pose: dict,
    hand_name: str,
    prop_name: str | None,
    m_wrist_prop: np.ndarray | None = None,
    table_y: float = -0.09,
    pose_id: str = "Cup",
    bone_mode: str = "hold",
):
    bones = [
        {
            "name": b["name"],
            "quaternion": b["restQuaternion"] if bone_mode == "rest" else b["quaternion"],
            "restQuaternion": b.get("restQuaternion", b["quaternion"]),
            "position": b.get("restPosition", b["position"]) if bone_mode == "rest" else b["position"],
            "position_blend": 0.0 if bone_mode == "rest" else 1.0,
        }
        for b in pose["bones"]
    ]

    if prop_name and m_wrist_prop is not None:
        # Upright prop at world origin, hand attached via exact inverse OIH
        hand_world_m = np.linalg.inv(m_wrist_prop)
        hand_world = _mat4_col_major(hand_world_m)
        prop_world = _mat4_col_major(np.eye(4))
        look_at = [0.0, 0.01, 0.0]
        half_ext = 0.14
        mesh_mode = "glb"
        linked = True
        actual_prop = prop_name
    else:
        # Hand-only centered framing; calibrated GLB parked off-camera (app.js requires prop_glb_url)
        hand_world = [
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            0.0, 0.03, 0.075, 1,
        ]
        prop_world = [
            0.001, 0, 0, 0,
            0, 0.001, 0, 0,
            0, 0, 0.001, 0,
            5, 5, 5, 1,
        ]
        look_at = [0.0, 0.015, 0.0]
        half_ext = 0.135
        mesh_mode = "none"
        linked = False
        actual_prop = "medicine_bottle_calibrated.glb"

    doc = {
        "schema": "storypipe.procedural.hand_three/0.2",
        "renderer": "skinned_glb",
        "fps": 1,
        "scene": {"table_y": float(table_y)},
        "camera": {
            "kind": "ortho",
            "ortho_half_w": half_ext,
            "ortho_half_h": half_ext,
            "near": 0.01,
            "far": 4.0,
            "fixed_look_at": look_at,
        },
        "views": {
            "front": {"azimuth_deg": 0, "elevation_deg": 8, "distance_m": 0.42},
            "side": {"azimuth_deg": 90, "elevation_deg": 8, "distance_m": 0.42},
            "q34": {"azimuth_deg": 40, "elevation_deg": 10, "distance_m": 0.42},
        },
        "materials": {
            "fill": "#aab494",
            "stroke": "#302c32",
            "bottle_body": "#c98e4d",
            "bottle_cap": "#ede5d7",
            "bottle_label": "#f3eddf",
            "bottle_cross": "#ab4545",
        },
        "assets": {
            "hand_glb": f"assets/{hand_name}",
            "prop_glb": f"assets/{actual_prop}",
            "pose_json": path.stem,
        },
        "grip": {
            "format": pose["format"],
            "version": pose["version"],
            "handedness": side,
            "handBone": "wrist",
            "stable": False,
            "bones": pose["bones"],
            "objectInHandBone": pose.get("objectInHandBone"),
        },
        "prop": {"allow_parametric": False, "mesh": mesh_mode},
        "frames": [
            {
                "i": 0,
                "t": 0.0,
                "phase": "rest" if bone_mode == "rest" else "hold",
                "bone_mode": bone_mode,
                "linked": linked,
                "bones": bones,
                "hand_world": hand_world,
                "prop_world": prop_world,
            }
        ],
        "notes": {"g02b": True, "retargeted": True, "pose_id": pose_id},
    }
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def export_posed_glb(hand: SkinnedHand, pose: dict, out_path: Path):
    """Write a static GLB with skinned positions baked (no joints) for reviewer FK checks."""
    locals_pose = {
        b["name"]: {"rotation": b["quaternion"], "translation": b["position"]}
        for b in pose["bones"]
        if "quaternion" in b and "position" in b
    }
    V, _ = hand.skin(locals_pose)
    F = hand.idx
    pos_f = V.astype(np.float32)
    idx_u = F.astype(np.uint16).reshape(-1)
    # flat normals
    nrm = np.zeros_like(pos_f)
    for tri in F:
        p0, p1, p2 = pos_f[tri]
        n = np.cross(p1 - p0, p2 - p0)
        ln = np.linalg.norm(n) or 1.0
        n = n / ln
        nrm[tri] += n
    nn = np.linalg.norm(nrm, axis=1, keepdims=True)
    nn[nn < 1e-8] = 1.0
    nrm_f = (nrm / nn).astype(np.float32)

    pos_b = pos_f.tobytes()
    nrm_b = nrm_f.tobytes()
    idx_b = idx_u.tobytes()
    blob = pos_b + nrm_b + idx_b
    pad = (4 - (len(blob) % 4)) % 4
    blob = blob + b"\x00" * pad
    gltf = {
        "asset": {"version": "2.0", "generator": "storypipe-g02b-posed"},
        "scenes": [{"nodes": [0]}],
        "scene": 0,
        "nodes": [{"mesh": 0, "name": "posed_hand"}],
        "meshes": [
            {
                "name": "posed_skin",
                "primitives": [
                    {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "mode": 4}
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
            {"bufferView": 2, "componentType": 5123, "count": len(idx_u), "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_b), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_b), "byteLength": len(nrm_b), "target": 34962},
            {
                "buffer": 0,
                "byteOffset": len(pos_b) + len(nrm_b),
                "byteLength": len(idx_b),
                "target": 34963,
            },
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
    out_path.write_bytes(bytes(glb))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--g02a",
        type=Path,
        default=Path.home()
        / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/GrokBot_G02A/G02A_GrokBot_20261214",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02b_work",
    )
    ap.add_argument(
        "--assets",
        type=Path,
        default=REPO / "experimental/procedural-hand-three/assets",
    )
    ap.add_argument("--reuse-grip", action="store_true")
    args = ap.parse_args()
    g02a = args.g02a
    out = args.out
    assets = args.assets
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("poses", "glb", "grip", "props", "jobs", "logs", "mapping"):
        (out / sub).mkdir(exist_ok=True)

    source_commit = "6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60"
    measures = {}
    poses = {}
    oih_mats = {}
    rest_poses = {}

    for side in ("right", "left"):
        src_rig = json.loads((g02a / f"rig/rig_source_{side}.json").read_text())
        tgt_rig = json.loads((g02a / f"rig/rig_target_{side}.json").read_text())
        pose_src = json.loads((g02a / f"poses/pose_source_{side}_Cup.json").read_text())
        map_path = g02a / f"mapping/mapping_proposal_{side}.json"
        pairs = load_mapping_pairs(map_path)
        (out / "mapping" / map_path.name).write_text(map_path.read_text(), encoding="utf-8")

        pose = retarget_pose(
            side=side,
            pose_id="Cup",
            source_rig=src_rig,
            target_rig=tgt_rig,
            pose_source=pose_src,
            mapping_pairs=pairs,
            source_commit=source_commit,
            mapping_path=str(map_path.name),
        )
        rest_src = json.loads(json.dumps(pose_src))
        rest_src["tracks"] = []
        rest_src["pose_id"] = "Rest"
        rest_pose = retarget_pose(
            side=side,
            pose_id="Rest",
            source_rig=src_rig,
            target_rig=tgt_rig,
            pose_source=rest_src,
            mapping_pairs=pairs,
            source_commit=source_commit,
            mapping_path=str(map_path.name),
        )
        rest_poses[side] = rest_pose

        hand_path = assets / f"webxr-{side}.glb"
        hand = SkinnedHand(hand_path)
        meas_path = out / "grip" / f"grip_measure_{side}_Cup.json"
        if args.reuse_grip and meas_path.is_file():
            meas = json.loads(meas_path.read_text())
        else:
            meas = measure_grip(hand, pose, side)
            meas_path.write_text(json.dumps(meas, indent=2) + "\n", encoding="utf-8")
        measures[side] = meas
        pose, m_wrist_prop = compute_wrist_oih(hand, pose, meas)
        poses[side] = pose
        oih_mats[side] = m_wrist_prop

        pose_path = out / "poses" / f"webxr-{side}-cup-retarget.pose.json"
        write_pose(pose_path, pose)
        write_pose(out / "poses" / f"webxr-{side}-rest-retarget.pose.json", rest_pose)
        export_posed_glb(hand, pose, out / "glb" / f"webxr-{side}-cup-retarget_baked.glb")
        print(
            f"{side}: D={meas.get('inscribed_diameter_mm')} mm "
            f"enc={meas.get('enclosure_deg')} "
            f"band={meas.get('usable_contact_band_length_mm')}",
            flush=True,
        )

    d_r = measures["right"].get("inscribed_diameter_mm")
    d_l = measures["left"].get("inscribed_diameter_mm")
    if d_r is None or d_l is None:
        raise SystemExit(f"grip measure failed: R={d_r} L={d_l}")
    d_body = round((float(d_r) + float(d_l)) / 2.0, 2)

    bottle_path = out / "props" / "medicine_bottle_cup_retarget.glb"
    prop_spec = build_medicine_bottle_glb(
        bottle_path, body_d_mm=d_body, measure={"right": measures["right"], "left": measures["left"]}
    )
    (out / "props" / "prop_manifest.json").write_text(
        json.dumps(prop_spec, indent=2) + "\n", encoding="utf-8"
    )
    reagent_path = out / "props" / "lab_reagent_cup_retarget.glb"
    reagent_spec = build_watertight_reagent_flask(
        reagent_path,
        grip_d_mm=d_body,
        grip_height_mm=prop_spec["grip_zone"]["height_mm"],
    )
    (out / "props" / "reagent_manifest.json").write_text(
        json.dumps(reagent_spec, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"bottle body D={d_body} mm watertight={prop_spec['topology']['watertight']} "
        f"reagent watertight={reagent_spec['topology']['watertight']}",
        flush=True,
    )

    for side in ("right", "left"):
        write_render_job(
            out / "jobs" / f"render_{side}_cup.json",
            side=side,
            pose=poses[side],
            hand_name=f"webxr-{side}.glb",
            prop_name=None,
            table_y=-0.09,
            pose_id="Cup",
            bone_mode="hold",
        )
        write_render_job(
            out / "jobs" / f"render_{side}_rest.json",
            side=side,
            pose=rest_poses[side],
            hand_name=f"webxr-{side}.glb",
            prop_name=None,
            table_y=-0.09,
            pose_id="Rest",
            bone_mode="rest",
        )
        write_render_job(
            out / "jobs" / f"render_{side}_cup_bottle.json",
            side=side,
            pose=poses[side],
            hand_name=f"webxr-{side}.glb",
            prop_name=bottle_path.name,
            m_wrist_prop=oih_mats[side],
            table_y=prop_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )
        write_render_job(
            out / "jobs" / f"render_{side}_cup_reagent.json",
            side=side,
            pose=poses[side],
            hand_name=f"webxr-{side}.glb",
            prop_name=reagent_path.name,
            m_wrist_prop=oih_mats[side],
            table_y=reagent_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )

    summary = {
        "schema": "g02b.summary/2",
        "status": "KANDIDAT — not PASS / not READY_FOR_REVIEW",
        "pose_id": "Cup",
        "source_commit": source_commit,
        "measured_inscribed_diameter_mm": {"right": d_r, "left": d_l},
        "bottle_body_diameter_mm": d_body,
        "method": "anatomical_frame_rest_relative_twist_outgoing",
        "watertight_bottle": prop_spec["topology"],
        "watertight_reagent": reagent_spec["topology"],
        "guide_55mm_note": "Ø55 mm was a G02a HL-scaled guide only; bottle uses measured target D.",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
