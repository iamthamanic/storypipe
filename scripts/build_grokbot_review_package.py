#!/usr/bin/env python3
"""Build portable GrokBot review package (Blocks A, B, C & Spatial Hand/Arm).

Modes:
  default (full): re-renders G02cd overlays, G03 side-by-side PHR-03, G04 7-phase +
                  per-hold-frame live contact metrics, Spatial 10-stage + occlusion,
                  then packages the portable ZIP pinned to current HEAD and writes
                  private ``g05/result.json``.
  --renders-only: skips final ZIP/g05 record (for visual inspection before commit).
  --package-only: bundles already-rendered stage outputs at current HEAD into ZIP.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "experimental/procedural-hand-three/src"))

from g02b_retarget_cup import SkinnedHand  # noqa: E402
from storypipe.procedural.handhold_grip import (  # noqa: E402
    _mat_from_trs,
    _mat_invert,
    _mat_mul,
    load_grip_first_bundle,
)
from storypipe.procedural.three_export import export_grip_first_clip_json  # noqa: E402


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_head() -> str:
    return subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()


def _load_glb_tris(glb_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Parse first mesh primitive triangles from binary GLB (local coords)."""
    raw = glb_path.read_bytes()
    off = 12
    gltf = None
    bin_blob = b""
    while off < len(raw):
        clen, ctype = struct.unpack_from("<II", raw, off)
        cdata = raw[off + 8 : off + 8 + clen]
        if ctype == 0x4E4F534A:
            gltf = json.loads(cdata.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_blob = cdata
        off += 8 + clen
    assert gltf is not None
    prim = gltf["meshes"][0]["primitives"][0]

    def read_acc(idx: int) -> np.ndarray:
        acc = gltf["accessors"][idx]
        bv = gltf["bufferViews"][acc["bufferView"]]
        start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        ct = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}[acc["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        stride = bv.get("byteStride")
        cnt = acc["count"]
        if stride and stride > ncomp * np.dtype(ct).itemsize:
            arr = np.empty((cnt, ncomp), dtype=ct)
            esz = np.dtype(ct).itemsize * ncomp
            for i in range(cnt):
                arr[i] = np.frombuffer(bin_blob, dtype=ct, count=ncomp, offset=start + i * stride)
            return arr
        arr = np.frombuffer(bin_blob, dtype=ct, count=cnt * ncomp, offset=start)
        return arr.reshape((cnt, ncomp)) if ncomp > 1 else arr

    pos = read_acc(prim["attributes"]["POSITION"]).astype(np.float64)
    idx = read_acc(prim["indices"]).astype(np.int32).reshape(-1, 3)
    return pos, idx


def _render_mesh_zbuf(
    verts: np.ndarray,
    tris: np.ndarray,
    vcolors: np.ndarray,
    *,
    view: str,
    center: np.ndarray,
    half_m: float = 0.115,
    size: int = 360,
    base_rgba: np.ndarray | None = None,
    alpha: float = 1.0,
) -> np.ndarray:
    """Fast orthographic software Z-buffer rasterizer for transparent contact overlays."""
    # Rotate around center
    p = verts - center
    if view == "front_dorsal":
        # Looking at palm/dorsal (+Z camera)
        R = np.eye(3)
    elif view == "q34":
        a = math.radians(40)
        R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    elif view == "profile_thumbside":
        a = math.radians(90)
        R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    else:  # palmar (backside)
        a = math.radians(180)
        R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])

    pr = p @ R.T
    sx = (pr[:, 0] / half_m * 0.5 + 0.5) * (size - 1)
    sy = (0.5 - pr[:, 1] / half_m * 0.5) * (size - 1)
    sz = pr[:, 2]

    if base_rgba is None:
        img = np.full((size, size, 4), [238, 238, 233, 255], dtype=np.float32)
    else:
        img = base_rgba.astype(np.float32).copy()
    zbuf = np.full((size, size), -1e9, dtype=np.float32)

    light = np.array([0.35, 0.55, 0.75])
    light /= np.linalg.norm(light)

    # Sort back-to-front when translucent
    tri_z = sz[tris].mean(axis=1)
    order = np.argsort(tri_z) if alpha < 1.0 else np.arange(len(tris))
    for ti in order:
        i0, i1, i2 = tris[ti]
        x0, y0, z0 = sx[i0], sy[i0], sz[i0]
        x1, y1, z1 = sx[i1], sy[i1], sz[i1]
        x2, y2, z2 = sx[i2], sy[i2], sz[i2]
        minx = max(0, int(math.floor(min(x0, x1, x2))))
        maxx = min(size - 1, int(math.ceil(max(x0, x1, x2))))
        miny = max(0, int(math.floor(min(y0, y1, y2))))
        maxy = min(size - 1, int(math.ceil(max(y0, y1, y2))))
        if minx > maxx or miny > maxy:
            continue
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-6:
            continue
        n = np.cross(pr[i1] - pr[i0], pr[i2] - pr[i0])
        nn = np.linalg.norm(n)
        shade = 0.72 + 0.28 * max(0.0, float(np.dot(n / (nn or 1.0), light)))
        c_avg = ((vcolors[i0] + vcolors[i1] + vcolors[i2]) / 3.0) * shade

        xs = np.arange(minx, maxx + 1, dtype=np.float32)[None, :]
        ys = np.arange(miny, maxy + 1, dtype=np.float32)[:, None]
        w0 = ((y1 - y2) * (xs - x2) + (x2 - x1) * (ys - y2)) / denom
        w1 = ((y2 - y0) * (xs - x2) + (x0 - x2) * (ys - y2)) / denom
        w2 = 1.0 - w0 - w1
        mask = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not np.any(mask):
            continue
        zz = w0 * z0 + w1 * z1 + w2 * z2
        if alpha >= 1.0:
            sub_z = zbuf[miny : maxy + 1, minx : maxx + 1]
            hit = mask & (zz > sub_z)
            if np.any(hit):
                sub_z[hit] = zz[hit]
                sub_img = img[miny : maxy + 1, minx : maxx + 1]
                sub_img[hit, :3] = np.clip(c_avg, 0, 255)
        else:
            sub_img = img[miny : maxy + 1, minx : maxx + 1]
            sub_z = zbuf[miny : maxy + 1, minx : maxx + 1]
            hit = mask & (zz > sub_z)
            if np.any(hit):
                sub_z[hit] = zz[hit]
                sub_img[hit, :3] = np.clip(sub_img[hit, :3] * (1.0 - alpha) + c_avg * alpha, 0, 255)
    return np.clip(img, 0, 255).astype(np.uint8)


def _render_penetration_overlay_sheets(bundle_dir: Path, out_dir: Path) -> list[Path]:
    """Render GrokBot-style 4-view translucent contact/penetration overlays for R & L."""
    summary = json.loads((bundle_dir / "summary.json").read_text())
    d_mm = float(summary["shared_diameter_mm"])
    r_m = d_mm / 2000.0
    bottle_verts, bottle_tris = _load_glb_tris(bundle_dir / "props/medicine_bottle_cup_retarget.glb")
    written: list[Path] = []
    views = ["front_dorsal", "q34", "profile_thumbside", "palmar"]

    for side in ("right", "left"):
        pose = json.loads((bundle_dir / "poses" / f"webxr-{side}-cup-retarget.pose.json").read_text())
        hand = SkinnedHand(REPO / f"experimental/procedural-hand-three/assets/webxr-{side}.glb")
        oih = pose["objectInHandBone"]
        m_oih = np.array(_mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))).reshape(4, 4, order="F")
        loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose["bones"]}
        Vp, Wm = hand.skin(loc)
        m_base = np.linalg.inv(Wm[hand.name["wrist"]] @ m_oih)
        Vw = (m_base[:3, :3] @ Vp.T).T + m_base[:3, 3]
        # Orient wrist upright in overlay camera: match GrokBot overlay (hand fingers +Y up, palm/dorsal +-Z)
        # Apply -90X then -90Y to map upright prop cylinder cleanly beside vertical hand
        # Actually just compute SDF in prop frame first, then orient hand vertically (wrist at bottom, tips +Y)!
        rr = np.hypot(Vw[:, 0], Vw[:, 2]) - r_m
        dy = np.maximum(-0.056 - Vw[:, 1], Vw[:, 1] - 0.036)
        sdf_mm = (np.hypot(np.maximum(rr, 0.0), np.maximum(dy, 0.0)) + np.minimum(np.maximum(rr, dy), 0.0)) * 1000.0

        # Transform BOTH hand & bottle into upright hand-bone frame (so wrist at bottom, fingers +Y, dorsal/palmar along Z!)
        m_wrist = Wm[hand.name["wrist"]]
        hand_to_vertical = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)
        # Wait: WebXR rest hand has -Z = fingers, +Y = dorsal -> R(+90 deg X) maps -Z -> +Y (up) and +Y -> +Z (front)!
        m_world_to_disp = hand_to_vertical @ np.linalg.inv(m_wrist) @ (m_wrist @ m_oih)
        # Since Vw is in prop frame: P_disp = hand_to_vertical @ m_oih @ [Vw, 1]
        M_prop_disp = hand_to_vertical @ m_oih
        Vh_disp = (M_prop_disp[:3, :3] @ Vw.T).T + M_prop_disp[:3, 3]
        Vb_disp = (M_prop_disp[:3, :3] @ bottle_verts.T).T + M_prop_disp[:3, 3]
        center = 0.5 * (Vh_disp.min(axis=0) + Vh_disp.max(axis=0))

        # Color vertices: beige skin, GREEN where |d|<=2mm, MAGENTA where pen > 0.5mm!
        vcol_h = np.tile(np.array([204.0, 184.0, 165.0]), (len(Vh_disp), 1))
        green = np.abs(sdf_mm) <= 2.0
        vcol_h[green] = np.array([75.0, 185.0, 95.0])
        mag = sdf_mm < -0.5
        vcol_h[mag] = np.array([225.0, 35.0, 195.0])
        vcol_b = np.tile(np.array([85.0, 125.0, 200.0]), (len(Vb_disp), 1))

        tiles = []
        for vw in views:
            img_h = _render_mesh_zbuf(Vh_disp, hand.idx, vcol_h, view=vw, center=center, half_m=0.115, size=340, alpha=1.0)
            img_hb = _render_mesh_zbuf(Vb_disp, bottle_tris, vcol_b, view=vw, center=center, half_m=0.115, size=340, base_rgba=img_h, alpha=0.45)
            tiles.append((Image.fromarray(img_hb, mode="RGBA"), vw))

        pad = 12
        tw, th = 340, 340
        header = 42
        sheet = Image.new("RGBA", (len(tiles) * tw + (len(tiles) + 1) * pad, th + header + 2 * pad), (242, 240, 234, 255))
        draw = ImageDraw.Draw(sheet)
        max_pen = round(max(0.0, -float(sdf_mm.min())), 3)
        n_mag = int(np.sum(mag))
        draw.text(
            (pad, 12),
            f"{side.upper()} D={d_mm}mm (Repaired g02cd) | max_pen={max_pen:.3f}mm | magenta(>0.5mm)_verts={n_mag} | hand_len_delta={summary['sides'][side]['hand_length_delta_pct']:+.2f}%",
            fill=(40, 38, 42, 255),
        )
        for idx, (im, lbl) in enumerate(tiles):
            x0 = pad + idx * (tw + pad)
            y0 = header + pad
            sheet.paste(im, (x0, y0))
            draw.rectangle([x0, y0, x0 + tw - 1, y0 + th - 1], outline=(48, 44, 50, 255), width=1)
            draw.text((x0 + 8, y0 + 6), lbl, fill=(40, 38, 42, 255))

        out_p = out_dir / f"OVERLAY_{side}_penetration_g02cd.png"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_p)
        written.append(out_p)
    return written


def _run_node_render(job_path: Path, out_dir: Path, *, views: str, frames: str, extra_assets: Path, size: int = 640) -> None:
    render_mjs = REPO / "experimental/procedural-hand-three/src/render.mjs"
    env = {**os.environ, "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}"}
    cmd = [
        "node", str(render_mjs),
        "--job", str(job_path),
        "--out", str(out_dir),
        "--views", views,
        "--frames", frames,
        "--size", str(size),
        "--extra-assets", str(extra_assets),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(REPO))
    if r.returncode != 0:
        raise RuntimeError(f"render.mjs failed ({r.returncode}):\n{r.stdout[-800:]}\n{r.stderr[-800:]}")


def _encode_mp4(frames_dir: Path, out_mp4: Path, fps: int = 24, res_str: str = "640x640") -> None:
    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps), "-pattern_type", "glob", "-i", str(frames_dir / "f*.png"),
        "-filter_complex", f"color=c=#f4f1ea:s={res_str}:r={fps}[bg];[bg][0:v]overlay=shortest=1,format=yuv420p",
        "-r", str(fps), "-fps_mode", "cfr",
        "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", str(out_mp4),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({r.returncode}): {r.stderr[-800:]}")


def _make_grid_sheet(items: list[tuple[Path, str]], out_path: Path, *, cols: int, thumb_w: int = 300, thumb_h: int = 300) -> None:
    rows = max(1, math.ceil(len(items) / cols))
    pad = 12
    lbl_h = 24
    sheet = Image.new("RGBA", (cols * thumb_w + (cols + 1) * pad, rows * (thumb_h + lbl_h) + (rows + 1) * pad), (242, 239, 231, 255))
    draw = ImageDraw.Draw(sheet)
    for idx, (p, lbl) in enumerate(items):
        r, c = divmod(idx, cols)
        x0 = pad + c * (thumb_w + pad)
        y0 = pad + r * (thumb_h + lbl_h + pad)
        with Image.open(p) as im:
            rgba = im.convert("RGBA").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        tile = Image.new("RGBA", (thumb_w, thumb_h), (247, 245, 240, 255))
        tile.alpha_composite(rgba)
        sheet.paste(tile, (x0, y0))
        draw.rectangle([x0 - 1, y0 - 1, x0 + thumb_w, y0 + thumb_h + lbl_h], outline=(48, 44, 50, 255), width=2)
        draw.rectangle([x0, y0 + thumb_h, x0 + thumb_w, y0 + thumb_h + lbl_h], fill=(48, 44, 50, 255))
        draw.text((x0 + 8, y0 + thumb_h + 5), lbl, fill=(247, 245, 240, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def _measure_all_hold_frames(job_path: Path, doc: dict, extra_assets: Path, out_json: Path) -> list[dict]:
    mc = REPO / "experimental/procedural-hand-three/src/measure-contact.mjs"
    env = {**os.environ, "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}"}
    results = []
    tmp_f = out_json.parent / "_tmp_hold_contact.json"
    for f in doc["frames"]:
        if not f.get("linked"):
            continue
        r = subprocess.run(
            ["node", str(mc), "--job", str(job_path), "--frame", str(f["i"]), "--out", str(tmp_f), "--extra-assets", str(extra_assets)],
            capture_output=True, text=True, env=env, cwd=str(REPO / "experimental/procedural-hand-three"), timeout=60,
        )
        if r.returncode != 0:
            raise RuntimeError(f"hold contact check failed frame {f['i']}: {r.stderr[-400:]}")
        c = json.loads(tmp_f.read_text())
        if not c.get("ok") or not c.get("full_hand_ok", True):
            raise RuntimeError(f"G04 hold frame {f['i']} ({f['phase']}) failed contact: max_pen={c.get('full_hand_max_penetration_mm')}")
        results.append({
            "frame": f["i"],
            "phase": f["phase"],
            "ok": c["ok"],
            "full_hand_ok": c.get("full_hand_ok"),
            "full_hand_max_penetration_mm": c.get("full_hand_max_penetration_mm"),
            "thumb_opposition_contact": c["thumb_opposition_contact"],
            "independent_finger_contacts": c["independent_finger_contacts"],
        })
    if tmp_f.is_file():
        tmp_f.unlink()
    out_json.write_text(json.dumps({"frames_checked": len(results), "results": results}, indent=2), encoding="utf-8")
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--renders-only", action="store_true")
    ap.add_argument("--package-only", action="store_true")
    args = ap.parse_args()

    priv = Path.home() / "storypipe-private/evidence-hand-integration"
    bundle_dir = priv / "g02v2_gripfirst/g02cd_work"
    phr03_path = priv / "gate0/refs/PHR1348-05_zielreferenz_PHR-03.png"
    stage_root = priv / "grokbot_review_stage"
    desktop_dir = Path.home() / "Desktop/StoryPipe_GrokBot_Review_2026-12-15"
    desktop_dir.mkdir(parents=True, exist_ok=True)

    if not args.package_only:
        if stage_root.exists():
            shutil.rmtree(stage_root)
        stage_root.mkdir(parents=True, exist_ok=True)

        # 1. G02cd overlays + copy bundle subset + rebuild inner SHA256SUMS.txt strictly over copied files
        g02_stage = stage_root / "g02cd"
        g02_stage.mkdir(parents=True)
        for sub in ("poses", "grip", "props", "contact"):
            shutil.copytree(bundle_dir / sub, g02_stage / sub)
        shutil.copy2(bundle_dir / "summary.json", g02_stage / "summary.json")
        g02_sums = [
            f"{_sha256(p)}  {p.relative_to(g02_stage).as_posix()}"
            for p in sorted(g02_stage.rglob("*"))
            if p.is_file() and p.name != "SHA256SUMS.txt"
        ]
        (g02_stage / "SHA256SUMS.txt").write_text("\n".join(g02_sums) + "\n", encoding="utf-8")
        overlays = _render_penetration_overlay_sheets(bundle_dir, g02_stage / "overlays")

        # 2. G03 & G04 on repaired grip (BOTH Right AND Left full 48f across front/q34/side!)
        g034_stage = stage_root / "g03_g04"
        g034_stage.mkdir(parents=True)

        def _render_side_48f(side: str) -> tuple[dict, list[dict]]:
            job_p = g034_stage / f"g04_{side}_48f_job.json"
            doc = export_grip_first_clip_json(bundle_dir, out_path=job_p, side=side, n_frames=48, fps=24)
            rdir = g034_stage / f"{side}_render"
            _run_node_render(job_p, rdir, views="front,q34,side", frames="all", extra_assets=bundle_dir / "props", size=640)
            for vw in ("front", "q34", "side"):
                _encode_mp4(rdir / vw, g034_stage / f"g04_{side}_{vw}_48f.mp4", fps=24, res_str="640x640")
            man = json.loads((rdir / "manifest.json").read_text(encoding="utf-8"))
            q34_frames = [f for f in man["frames"] if f["view"] == "q34"]
            picks = []
            for ph in ("approach", "close", "hold", "lift", "rotate", "place", "release"):
                match = [f for f in q34_frames if f["phase"] == ph]
                if match:
                    pick = match[len(match) // 2]
                    picks.append((rdir / pick["path"], f"{side[0].upper()} f{pick['i']:02d} {ph}"))
            sheet_name = "g04_7phase_q34_sheet.png" if side == "right" else "g04_7phase_left_q34_sheet.png"
            _make_grid_sheet(picks, g034_stage / sheet_name, cols=4, thumb_w=320, thumb_h=320)
            hc_name = "g04_hold_contacts.json" if side == "right" else "g04_left_hold_contacts.json"
            h_contacts = _measure_all_hold_frames(job_p, doc, bundle_dir / "props", g034_stage / hc_name)
            return man, h_contacts

        r_man, hold_contacts = _render_side_48f("right")
        l_man, left_hold_contacts = _render_side_48f("left")

        # Side-view + framing verification contact sheet for R & L across approach/hold/lift/release
        side_picks: list[tuple[Path, str]] = []
        for side, man in (("right", r_man), ("left", l_man)):
            rdir = g034_stage / f"{side}_render"
            for ph in ("approach", "hold", "lift", "release"):
                fr = next(f for f in man["frames"] if f["view"] == "side" and f["phase"] == ph)
                side_picks.append((rdir / fr["path"], f"{side.upper()} side f{fr['i']:02d} {ph}"))
        _make_grid_sheet(side_picks, g034_stage / "g04_side_views_rl_sheet.png", cols=4, thumb_w=320, thumb_h=320)

        # G03 Side-by-side PHR-03 sheet (Right & Left hold in front/q34/side)
        shutil.copy2(phr03_path, g034_stage / "PHR-03_reference.png")
        sbs_items: list[tuple[Path, str]] = [(phr03_path, "PHR-03 Reference")]
        for vw in ("front", "q34", "side"):
            rf = next(f for f in r_man["frames"] if f["view"] == vw and f["phase"] == "hold")
            sbs_items.append((g034_stage / "right_render" / rf["path"], f"RIGHT hold ({vw})"))
        for vw in ("front", "q34", "side"):
            lf = next(f for f in l_man["frames"] if f["view"] == vw and f["phase"] == "hold")
            sbs_items.append((g034_stage / "left_render" / lf["path"], f"LEFT hold ({vw})"))
        _make_grid_sheet(sbs_items, g034_stage / "g03_katulu_vs_phr03_side_by_side.png", cols=4, thumb_w=340, thumb_h=340)

        # 3. Spatial Hand & Arm 10-stage + Behind-body occlusion on repaired grip
        subprocess.run(
            [sys.executable, str(REPO / "scripts/run_spatial_hand_arm_demo.py")],
            check=True,
            cwd=str(REPO),
            env={**os.environ, "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}"},
        )
        sp_src = priv / "spatial_hand_arm_20261215"
        sp_dst = stage_root / "spatial_hand_arm"
        sp_dst.mkdir(parents=True)
        for sub in ("ten_stage_perspective", "ten_stage_ortho", "behind_body_occlusion"):
            d = sp_dst / sub
            d.mkdir(parents=True)
            shutil.copy2(sp_src / sub / f"{sub}.mp4", d / f"{sub}.mp4")
            shutil.copy2(sp_src / sub / f"contact_sheet_{sub}.png", d / f"contact_sheet_{sub}.png")
            shutil.copy2(sp_src / sub / f"{sub}_transform_log.json", d / f"{sub}_transform_log.json")
            shutil.copy2(sp_src / sub / "render/frame_metrics.json", d / "frame_metrics.json")
        shutil.copy2(sp_src / "spatial_acceptance_report.json", sp_dst / "spatial_acceptance_report.json")

        for p in overlays + [
            g034_stage / "g04_7phase_q34_sheet.png",
            g034_stage / "g04_7phase_left_q34_sheet.png",
            g034_stage / "g04_side_views_rl_sheet.png",
            g034_stage / "g03_katulu_vs_phr03_side_by_side.png",
            sp_dst / "ten_stage_perspective/contact_sheet_ten_stage_perspective.png",
            sp_dst / "ten_stage_ortho/contact_sheet_ten_stage_ortho.png",
            sp_dst / "behind_body_occlusion/contact_sheet_behind_body_occlusion.png",
        ]:
            shutil.copy2(p, desktop_dir / p.name)
        print("Renders ready for inspection:", len(hold_contacts), "R hold +", len(left_hold_contacts), "L hold frames checked")

    if args.renders_only:
        return

    # Build portable ZIP with relative manifest + SHA256SUMS + private g05/result.json
    head = _git_head()
    short = head[:8]
    summary = load_grip_first_bundle(bundle_dir, side="right")  # validates sha/compat
    g02_sum = json.loads((bundle_dir / "summary.json").read_text())

    # Normalize spatial_acceptance_report.json paths inside stage_root to portable relative ZIP paths
    sp_report_p = stage_root / "spatial_hand_arm/spatial_acceptance_report.json"
    if sp_report_p.is_file():
        sp_raw = sp_report_p.read_text(encoding="utf-8")
        sp_doc = json.loads(sp_raw)
        for sub, info in (sp_doc.get("runs") or {}).items():
            if not isinstance(info, dict):
                continue
            info["frame_metrics"] = f"spatial_hand_arm/{sub}/frame_metrics.json"
            info["transform_log"] = f"spatial_hand_arm/{sub}/{sub}_transform_log.json"
            info["contact_sheet"] = f"spatial_hand_arm/{sub}/contact_sheet_{sub}.png"
            info["mp4"] = f"spatial_hand_arm/{sub}/{sub}.mp4"
            info.pop("render_manifest", None)
        normalized = json.dumps(sp_doc, indent=2) + "\n"
        assert "/Users/" not in normalized, "spatial_acceptance_report.json still contains absolute /Users/ path"
        sp_report_p.write_text(normalized, encoding="utf-8")

    # Collect relative file entries
    file_entries = []
    sha_lines = []
    for p in sorted(stage_root.rglob("*")):
        if not p.is_file() or p.relative_to(stage_root).as_posix() in ("manifest.json", "SHA256SUMS.txt"):
            continue
        rel = p.relative_to(stage_root).as_posix()
        sh = _sha256(p)
        file_entries.append({"path": rel, "sha256": sh, "bytes": p.stat().st_size})
        sha_lines.append(f"{sh}  {rel}")

    manifest_doc = {
        "schema": "storypipe.grokbot_review_package/2.0",
        "engine_sha": head,
        "portable_paths": True,
        "shared_diameter_mm": g02_sum["shared_diameter_mm"],
        "sides_summary": g02_sum["sides"],
        "files": file_entries,
        "reproduction": {
            "g02cd_freeze": ".venv/bin/python experimental/procedural-hand-three/src/g02cd_freeze.py",
            "build_review_package": ".venv/bin/python scripts/build_grokbot_review_package.py --package-only",
            "hand_gates": ".venv/bin/storypipe hand-gates --mode ready --json",
            "pytest": "HOME=/tmp/empty_ci DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib .venv/bin/python -m pytest -q",
        },
    }
    manifest_path = stage_root / "manifest.json"
    manifest_bytes = (json.dumps(manifest_doc, indent=2) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    sha_lines.append(f"{manifest_sha}  manifest.json")
    (stage_root / "SHA256SUMS.txt").write_text("\n".join(sorted(sha_lines)) + "\n", encoding="utf-8")

    # Keep prior ZIPs (do not unlink). New pin gets a new filename; independent gate_check.check_g05 scores PASS/FAIL.
    zip_name = f"GROKBOT_REVIEW_{short}.zip"
    zip_path = priv / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(stage_root.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=p.relative_to(stage_root).as_posix())
    zip_sha = _sha256(zip_path)
    (priv / f"{zip_name}.sha256").write_text(f"{zip_sha}  {zip_name}\n", encoding="utf-8")

    g05_dir = priv / "g05"
    g05_dir.mkdir(parents=True, exist_ok=True)
    # Immutable inventory (never overwritten by check_g05 / write_gate_result).
    g05_doc = {
        "schema": "storypipe.hand_integration.package_inventory/1.0",
        "gate": "g05",
        "status": "BUILT",
        "exit_code": 0,
        "engine_sha": head,
        "command": "scripts/build_grokbot_review_package.py (inventory only; run storypipe hand-gates --gate g05)",
        "pytest_nodeids": [
            "tests/test_hand_integration_gates_g05.py",
            "tests/test_grip_first_contract.py",
            "tests/test_spatial_hand_arm.py",
        ],
        "raw_evidence": {
            "zip_relpath": zip_name,
            "zip_sha256": zip_sha,
            "manifest_sha256": manifest_sha,
            "shared_diameter_mm": g02_sum["shared_diameter_mm"],
            "portable": True,
        },
        "reasons": [
            f"portable review ZIP {zip_name} inventory written for {short}; G05 PASS only via check_g05",
        ],
        "evidence": {
            "zip_relpath": zip_name,
            "zip_sha256": zip_sha,
            "manifest_sha256": manifest_sha,
        },
    }
    inv_path = g05_dir / "package_inventory.json"
    inv_path.write_text(json.dumps(g05_doc, indent=2) + "\n", encoding="utf-8")
    # Compatibility pointer for older tooling; check_g05 prefers package_inventory.json.
    (g05_dir / "result.json").write_text(json.dumps(g05_doc, indent=2) + "\n", encoding="utf-8")

    # Mirror ZIP + SHA256 to Desktop for immediate sharing
    shutil.copy2(zip_path, desktop_dir / zip_name)
    shutil.copy2(priv / f"{zip_name}.sha256", desktop_dir / f"{zip_name}.sha256")
    print(json.dumps({"zip": str(zip_path), "zip_sha256": zip_sha, "manifest_sha256": manifest_sha, "engine_sha": head}, indent=2))


if __name__ == "__main__":
    main()
