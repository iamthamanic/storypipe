"""Safe conversion of environment source packs into preferred GLB.

Preferred path: already-GLB. Poly Haven glTF (+bin +textures) is packed via trimesh.
Optional Blender headless conversion when available; otherwise quarantine non-GLB formats
that cannot be packed. Blender is never a hard production dependency.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..errors import StoryPipeError
from ..util import sha_file, utc_now


def blender_available() -> str | None:
    for name in ("blender", "Blender"):
        p = shutil.which(name)
        if p:
            return p
    return None


def pack_gltf_dir_to_glb(gltf_path: Path, out_glb: Path) -> dict:
    """Pack a local glTF 2.0 file (+ siblings) into a single embedded GLB using trimesh."""
    try:
        import trimesh
    except ImportError as e:
        raise StoryPipeError("ENV_CONVERT", "trimesh required for glTF→GLB packing; pip/uv install trimesh") from e
    gltf_path = Path(gltf_path)
    if not gltf_path.is_file():
        raise StoryPipeError("ENV_CONVERT", f"gltf missing: {gltf_path}")
    scene = trimesh.load(str(gltf_path), force="scene")
    data = scene.export(file_type="glb")
    if not isinstance(data, (bytes, bytearray)):
        data = bytes(data)
    out_glb = Path(out_glb)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    out_glb.write_bytes(data)
    return {
        "format": "glb",
        "path": str(out_glb),
        "sha256": sha_file(out_glb),
        "bytes": out_glb.stat().st_size,
        "tool": "trimesh",
        "utc": utc_now(),
    }


def convert_with_blender(src: Path, out_glb: Path, *, timeout_s: float = 180.0) -> dict:
    """Optional Blender headless conversion. Fails closed if Blender is absent."""
    blender = blender_available()
    if not blender:
        raise StoryPipeError("ENV_CONVERT_BLOCKED", "Blender not installed; cannot convert non-GLB source",
                             retryable=False)
    src, out_glb = Path(src), Path(out_glb)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    script = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
src = r"{src}"
out = r"{out_glb}"
ext = src.lower().rsplit('.', 1)[-1]
if ext == 'fbx':
    bpy.ops.import_scene.fbx(filepath=src)
elif ext in ('obj',):
    bpy.ops.wm.obj_import(filepath=src)
elif ext in ('blend',):
    bpy.ops.wm.open_mainfile(filepath=src)
else:
    raise SystemExit(f'unsupported: {{ext}}')
bpy.ops.export_scene.gltf(filepath=out, export_format='GLB')
"""
    with tempfile.TemporaryDirectory(prefix="sp-env-blend-") as td:
        sp = Path(td) / "convert.py"
        sp.write_text(script, encoding="utf-8")
        try:
            p = subprocess.run(
                [blender, "--background", "--python", str(sp)],
                capture_output=True, text=True, timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as e:
            raise StoryPipeError("ENV_CONVERT", f"Blender timed out after {timeout_s}s", retryable=True) from e
        if p.returncode != 0 or not out_glb.is_file():
            raise StoryPipeError("ENV_CONVERT", f"Blender failed: {(p.stderr or p.stdout)[-500:]}")
    return {
        "format": "glb",
        "path": str(out_glb),
        "sha256": sha_file(out_glb),
        "bytes": out_glb.stat().st_size,
        "tool": "blender-headless",
        "blender": blender,
        "utc": utc_now(),
    }


def ensure_glb(src: Path, work_dir: Path, *, allow_blender: bool = True) -> dict:
    """Return a local GLB path for src (copy or convert)."""
    src = Path(src)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()
    if ext == ".glb":
        dest = work_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        return {"format": "glb", "path": str(dest), "sha256": sha_file(dest), "bytes": dest.stat().st_size,
                "tool": "copy", "utc": utc_now()}
    if ext in (".gltf",):
        return pack_gltf_dir_to_glb(src, work_dir / (src.stem + ".glb"))
    if allow_blender and ext in (".fbx", ".obj", ".blend"):
        try:
            return convert_with_blender(src, work_dir / (src.stem + ".glb"))
        except StoryPipeError as e:
            if e.code == "ENV_CONVERT_BLOCKED":
                raise
            raise
    raise StoryPipeError(
        "ENV_CONVERT_BLOCKED",
        f"cannot convert {ext} without Blender; quarantine or supply GLB/glTF",
        details=[{"path": str(src), "ext": ext, "blender": blender_available()}],
    )


def glb_header_info(path: Path) -> dict:
    """Minimal GLB validation (embedded buffers only)."""
    import struct

    p = Path(path)
    with open(p, "rb") as fh:
        head = fh.read(20)
        if len(head) < 20 or head[:4] != b"glTF":
            raise StoryPipeError("ENV_GLB_INVALID", f"{p.name}: not GLB")
        version, length, clen, ctype = struct.unpack("<IIII", head[4:20])
        if version != 2 or ctype != 0x4E4F534A:
            raise StoryPipeError("ENV_GLB_INVALID", f"{p.name}: bad glTF version/chunk")
        doc = json.loads(fh.read(clen).decode("utf-8"))
    for kind in ("buffers", "images"):
        for i, b in enumerate(doc.get(kind) or []):
            uri = b.get("uri")
            if uri is not None and not str(uri).startswith("data:"):
                raise StoryPipeError("ENV_GLB_EXTERNAL_URI", f"{p.name}: {kind}[{i}] external uri {uri[:60]!r}")
    return {
        "meshes": len(doc.get("meshes") or []),
        "materials": len(doc.get("materials") or []),
        "bytes": p.stat().st_size,
        "generator": (doc.get("asset") or {}).get("generator"),
    }
