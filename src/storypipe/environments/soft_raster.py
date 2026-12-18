"""Deterministic software rasterizer: GLB → RGBA PNG (no GPU / Blender required).

Used for environment/prop preview plates and hybrid backdrop generation on Apple Silicon
when an external render3d.command is not configured. Painter's algorithm over triangle
centroids; output is reproducible for a fixed camera and mesh.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

from ..errors import StoryPipeError
from ..util import sha_file


def _load_meshes(glb_path: Path):
    try:
        import trimesh
    except ImportError as e:
        raise StoryPipeError("ENV_RASTER", "trimesh required for soft raster") from e
    scene = trimesh.load(str(glb_path), force="scene")
    if hasattr(scene, "dump"):
        geoms = []
        for name, geom in scene.geometry.items():
            tf = scene.graph.get(name)[0] if name in dict(scene.graph.nodes_geometry) else np.eye(4)
            # trimesh scene graph lookup
            try:
                tf = scene.graph.get(name)[0]
            except Exception:
                tf = np.eye(4)
            mesh = geom.copy()
            if hasattr(mesh, "apply_transform"):
                mesh.apply_transform(tf)
            if hasattr(mesh, "triangles"):
                geoms.append(mesh)
        if not geoms and isinstance(scene, trimesh.Trimesh):
            geoms = [scene]
        return geoms
    if hasattr(scene, "triangles"):
        return [scene]
    raise StoryPipeError("ENV_RASTER", f"no triangles in {glb_path}")


def render_glb_png(
    glb_path: Path,
    out_png: Path,
    *,
    size: tuple[int, int] = (540, 960),
    yaw_deg: float = 25.0,
    pitch_deg: float = -15.0,
    bg_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
    fill_rgb: tuple[int, int, int] = (120, 140, 145),
    stroke_rgb: tuple[int, int, int] | None = (48, 44, 50),
) -> dict:
    """Orthographic soft render of a GLB into an RGBA PNG."""
    glb_path, out_png = Path(glb_path), Path(out_png)
    meshes = _load_meshes(glb_path)
    tris = []
    for m in meshes:
        t = np.asarray(m.triangles, dtype=np.float64)
        if t.size:
            tris.append(t)
    if not tris:
        raise StoryPipeError("ENV_RASTER", f"empty mesh: {glb_path}")
    verts = np.concatenate(tris, axis=0)  # (N,3,3)
    # center + scale
    pts = verts.reshape(-1, 3)
    center = pts.mean(axis=0)
    pts = pts - center
    scale = float(np.abs(pts).max()) or 1.0
    pts = pts / scale
    verts = pts.reshape(-1, 3, 3)

    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    # R = Rx(pitch) * Ry(yaw)
    R = np.array([
        [cy, 0, sy],
        [sy * sp, cp, -cy * sp],
        [-sy * cp, sp, cy * cp],
    ], dtype=np.float64)
    v = verts @ R.T  # (N,3,3)

    w, h = int(size[0]), int(size[1])
    margin = 0.08
    xs, ys = v[:, :, 0], v[:, :, 1]
    minx, maxx = float(xs.min()), float(xs.max())
    miny, maxy = float(ys.min()), float(ys.max())
    span = max(maxx - minx, maxy - miny, 1e-6)
    sx = (1 - 2 * margin) * min(w, h) / span
    cx = w / 2
    cy_ = h * 0.62  # ground bias for vertical frame

    depth = v[:, :, 2].mean(axis=1)
    order = np.argsort(depth)  # far → near

    img = Image.new("RGBA", (w, h), bg_rgba)
    # draw with pillow polygons
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img, "RGBA")
    for i in order:
        tri = v[i]
        poly = []
        for p in tri:
            px = cx + (p[0] - (minx + maxx) / 2) * sx
            py = cy_ - (p[1] - (miny + maxy) / 2) * sx
            poly.append((px, py))
        # shade by depth
        t = (depth[i] - depth.min()) / (float(depth.max() - depth.min()) + 1e-9)
        col = tuple(int(c * (0.65 + 0.35 * (1 - t))) for c in fill_rgb) + (255,)
        draw.polygon(poly, fill=col, outline=stroke_rgb + (255,) if stroke_rgb else None)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return {
        "path": str(out_png),
        "sha256": sha_file(out_png),
        "size": [w, h],
        "yaw_deg": yaw_deg,
        "pitch_deg": pitch_deg,
        "source_glb": sha_file(glb_path),
        "triangles": int(len(order)),
        "renderer": "storypipe.environments.soft_raster/1",
    }


def render_template_soft(job: dict, out_png: Path, *, width: int = 1080, height: int = 1920) -> dict:
    """Software fallback when node-canvas / WebGL is unavailable (procedural shell + boxes)."""
    import math

    from PIL import Image, ImageDraw

    out_png = Path(out_png)
    shell = job.get("shell") or {}
    lighting = job.get("lighting") or {}
    ambient = float(lighting.get("ambient", 0.35))
    cam = job.get("camera") or {}
    yaw = float(cam.get("yaw_deg", 25))
    pitch = float(cam.get("pitch_deg", -12))

    sky = (int(120 + 40 * ambient), int(140 + 30 * ambient), int(160 + 20 * ambient))
    img = Image.new("RGB", (width, height), sky)
    draw = ImageDraw.Draw(img)
    shell_type = shell.get("type", "interior_box")
    if shell_type in ("exterior_pad", "exterior_ground"):
        draw.rectangle([0, int(height * 0.55), width, height], fill=(90, 110, 78))
        draw.polygon([(0, 0), (width, 0), (width, int(height * 0.45)), (0, int(height * 0.52))], fill=(135, 185, 220))
    else:
        draw.rectangle([0, int(height * 0.58), width, height], fill=(200, 192, 180))
        draw.rectangle([0, 0, width, int(height * 0.18)], fill=(228, 224, 216))

    cx, cy = width * 0.5, height * 0.62
    scale = min(width, height) * 0.08
    yaw_r = math.radians(yaw)
    cos_y, sin_y = math.cos(yaw_r), math.sin(yaw_r)

    def project(x, y, z):
        xr = x * cos_y + z * sin_y
        zr = -x * sin_y + z * cos_y
        yr = y + zr * math.sin(math.radians(pitch)) * 0.15
        px = cx + xr * scale
        py = cy - yr * scale - zr * scale * 0.35
        return px, py, zr

    raw_objs = job.get("objects") or []
    parsed = []
    for obj in raw_objs:
        if isinstance(obj, dict) and "position" in obj:
            parsed.append(obj)
        elif isinstance(obj, dict) and "transform" in obj:
            parsed.append(obj["transform"])
    parsed.sort(key=lambda o: o.get("position", [0, 0, 0])[2], reverse=True)
    for obj in parsed:
        pos = obj.get("position") or [0, 0, 0]
        x, y, z = float(pos[0]), float(pos[1]) + 0.5, float(pos[2])
        px, py, depth = project(x, y, z)
        w, h = scale * 0.55, scale * 0.65
        shade = int(90 + 70 * (1 - min(max(depth + 3, -3), 5) / 8) + 40 * ambient)
        col = (shade, int(shade * 0.92), int(shade * 0.85))
        draw.rectangle([px - w / 2, py - h, px + w / 2, py], fill=col, outline=(48, 44, 50))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return {
        "output": str(out_png),
        "sha256": sha_file(out_png),
        "bytes": out_png.stat().st_size,
        "renderer": "storypipe.environments.soft_raster/template/1",
        "technical_status": "TECHNICAL_PASS",
        "review_status": "NOT_REVIEWED",
        "fallback": True,
    }
