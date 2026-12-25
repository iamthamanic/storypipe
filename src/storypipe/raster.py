"""(0.8) Typed raster assets: approved local RGBA PNGs and ordered PNG sequences as props, backgrounds and foreground layers.

Rasters are library data, never authored SVG: the SVG sanitizer still rejects <image> in art files. The engine itself places a
validated raster as an <image> with an embedded data URI, so the frame key (hash of the SVG bytes) covers the pixels and no
file or network lookup happens at render time. Checks: inside the library root (symlinks resolved), PNG signature, size and
pixel limits, RGBA where the layer needs transparency, hashes in the index and re-verified on use.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from .errors import StoryPipeError
from .svgsafe import tag
from .util import inside, sha_file

PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_BYTES = 64 * 1024 * 1024
MAX_SIDE = 8192
MAX_FRAMES = 2000


def inspect_png(
    root: Path,
    rel: str,
    need_alpha: bool,
    *,
    root_resolved: Path | None = None,
    resolved_path: Path | None = None,
    size: int | None = None,
) -> dict:
    """Validate one PNG of the library in a single read; returns {path, sha256, w, h, mode, has_alpha}."""
    p = resolved_path if resolved_path is not None else inside(root, rel, "raster path", root_resolved=root_resolved)
    if size is None:
        try:
            st = p.stat()
        except OSError:
            raise StoryPipeError("ASSET_MISSING", f"raster missing: {rel}") from None
        if not p.is_file():
            raise StoryPipeError("ASSET_MISSING", f"raster missing: {rel}")
        size = st.st_size
    if size > MAX_BYTES:
        raise StoryPipeError("RASTER_INVALID", f"{rel}: larger than {MAX_BYTES} bytes")
    data = p.read_bytes()
    if data[:8] != PNG_SIG:
        raise StoryPipeError("RASTER_INVALID", f"{rel}: not a PNG file")
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        if w > MAX_SIDE or h > MAX_SIDE:
            raise StoryPipeError("RASTER_INVALID", f"{rel}: {w}x{h} exceeds {MAX_SIDE} px")
        mode = im.mode
        has_alpha = mode in ("RGBA", "LA") or "transparency" in im.info
        if need_alpha and mode != "RGBA":
            raise StoryPipeError("RASTER_ALPHA", f"{rel}: needs straight-alpha RGBA (mode {mode})")
        im.load()
    return {"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "w": w, "h": h, "mode": mode, "has_alpha": has_alpha}


def index_meta(root: Path, spec, kind: str, *, path_resolver=None, stat_cache: dict | None = None) -> dict:
    """Manifest raster spec -> index fields. spec = "<file>.png" or {raster: path | [paths], exposure?, loop?, source?}.
    Props and foreground layers need RGBA; a background back layer may be opaque."""
    if isinstance(spec, str):
        spec = {"raster": spec}
    files = spec["raster"] if isinstance(spec["raster"], list) else [spec["raster"]]
    if not files or len(files) > MAX_FRAMES:
        raise StoryPipeError("RASTER_INVALID", f"raster sequence needs 1-{MAX_FRAMES} frames")
    need_alpha = kind != "background_back"
    root_res = Path(root).resolve() if path_resolver is None else None

    def _one(f: str) -> dict:
        p = path_resolver(f) if path_resolver is not None else inside(root, f, "raster path", root_resolved=root_res)
        if stat_cache is not None:
            hit = stat_cache.get((f, need_alpha, p))
            if hit is not None:
                return dict(hit)
        return inspect_png(root, f, need_alpha, root_resolved=root_res, resolved_path=p)

    if len(files) > 4:
        workers = min(12, os.cpu_count() or 4)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            frames = list(ex.map(_one, files))
    else:
        frames = [_one(f) for f in files]
    if len({(f["w"], f["h"]) for f in frames}) != 1:
        raise StoryPipeError("RASTER_INVALID", f"raster sequence {files[0]}: frames differ in size")
    exp = int(spec.get("exposure", 1))
    if not 1 <= exp <= 24:
        raise StoryPipeError("RASTER_INVALID", f"raster exposure must be 1-24, got {exp}")
    fg = spec.get("frame_grips")  # rotating sequences: grip points per image (raster px), aligned with the frame list
    if fg is not None:
        if len(fg) != len(frames):
            raise StoryPipeError("RASTER_INVALID", f"frame_grips has {len(fg)} entries for {len(frames)} frames")
        for f, g in zip(frames, fg):
            f["grips"] = g
    out = {"frames": frames, "exposure": exp, "loop": bool(spec.get("loop", True)), "alpha": "straight"}
    if "shot_local" in spec:
        if kind not in ("background_back", "foreground") or type(spec["shot_local"]) is not bool:
            raise StoryPipeError("RASTER_INVALID", "shot_local requires a boolean on a background")
        if spec["shot_local"]:
            out["shot_local"] = True
    if "start_on_show" in spec:
        if kind != "prop" or type(spec["start_on_show"]) is not bool:
            raise StoryPipeError("RASTER_INVALID", "start_on_show requires a boolean on a prop")
        if spec["start_on_show"]:
            out["start_on_show"] = True
    if spec.get("source"):  # provenance of a rendered raster (model hash, renderer id); informational
        out["source_model"] = spec["source"]
    return out


@lru_cache(maxsize=256)
def _data_uri(path: str, sha: str) -> str:
    return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


def frame_for(entry: dict, frame: int, start: int | None = None) -> dict:
    """Sequence frame shown at a frame number (exposure n holds each image n frames; loop or hold the last).
    (0.9) `start` delays the sequence until that frame; before start the first image is held."""
    r = entry["raster"]
    n = len(r["frames"])
    f = frame if start is None else max(0, frame - int(start))
    i = f // max(1, int(r.get("exposure", 1)))
    return r["frames"][i % n if r.get("loop", True) else min(i, n - 1)]


def image_element(library, entry: dict, frame: int, prefix: str, start: int | None = None) -> ET.Element:
    """<image> of the raster frame in asset px (viewBox = 0 0 w h); the file hash is re-verified before embedding."""
    fr = frame_for(entry, frame, start)
    p = library.file(fr["path"])
    if sha_file(p) != fr["sha256"]:
        raise StoryPipeError("ASSET_HASH_MISMATCH", f"{entry['id']}: raster {fr['path']} changed on disk; reindex")
    return ET.Element(tag("image"), {"id": f"{prefix}_raster", "x": "0", "y": "0", "width": str(fr["w"]), "height": str(fr["h"]),
                                     "href": _data_uri(str(p), fr["sha256"]), "preserveAspectRatio": "none"})
