"""Frame rendering (CairoSVG + Pillow captions), content-addressed frame cache, H.264/AAC export and verification."""
from __future__ import annotations

import io
import json
import multiprocessing as mp
import subprocess
import time
from functools import lru_cache
from importlib import metadata
from pathlib import Path

from . import proc
from .errors import StoryPipeError
from .util import sha_file

RENDERER_VERSION = "frame-r2"


def renderer_identity(project) -> dict:
    cap = project.data["captions"]
    font = cap.get("font")
    return {"renderer": RENDERER_VERSION, "cairosvg": metadata.version("cairosvg"), "pillow": metadata.version("pillow"),
            "font": font, "font_sha256": sha_file(Path(font)) if font and Path(font).is_file() else None}


@lru_cache(maxsize=32)
def _font(path, size, variation):
    from PIL import ImageFont
    if not path:
        return ImageFont.load_default(size)
    f = ImageFont.truetype(path, size)
    if variation:
        try:
            f.set_variation_by_name(variation)
        except (OSError, ValueError, AttributeError):
            pass
    return f


def busyness(svg: bytes, post, boxes, W: int, H: int, heads: list, ink_light: bool = True, lowres: int = 270) -> list[dict]:
    """(0.3) score candidate caption boxes on a low-res render of the frame (no caption): edge density, brightness
    (light caption text needs a dark backdrop), overlap with head boxes. Lower is better. Deterministic."""
    import cairosvg
    import numpy as np
    from PIL import Image
    k = lowres / W
    w, h = lowres, max(1, int(round(H * k)))
    img = apply_post(Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg, output_width=w, output_height=h))).convert("RGB"), post)
    g = np.asarray(img.convert("L"), dtype=np.float32) / 255.0
    gx = np.abs(np.diff(g, axis=1))[:-1, :]
    gy = np.abs(np.diff(g, axis=0))[:, :-1]
    edge = gx + gy
    out = []
    for b in boxes:
        x0, y0, x1, y1 = [int(round(v * k)) for v in b]
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w - 1, x1), min(h - 1, y1)
        reg_e = edge[y0:y1, x0:x1]
        reg_l = g[y0:y1, x0:x1]
        busy = float(np.mean(reg_e > 0.08)) if reg_e.size else 1.0
        lum = float(np.mean(reg_l)) if reg_l.size else 0.0
        face = 0.0
        for hb in heads:
            ix = max(0.0, min(b[2], hb[2]) - max(b[0], hb[0]))
            iy = max(0.0, min(b[3], hb[3]) - max(b[1], hb[1]))
            face = max(face, ix * iy / max(1.0, (hb[2] - hb[0]) * (hb[3] - hb[1])))
        bright = max(0.0, lum - 0.55) * 2 if ink_light else max(0.0, 0.45 - lum) * 2
        out.append({"box": list(b), "busy": round(busy, 4), "lum": round(lum, 4), "face": round(face, 4),
                    "score": round(busy + bright + 10 * face, 4)})
    return out


def layout_caption(cap_state: dict, cap_cfg: dict, box, scale: float = 1.0) -> dict:
    """Fit the chunk inside the caption box; returns draw ops + bbox (screen px at full resolution * scale)."""
    from PIL import Image, ImageDraw
    emph = {k.lower().strip(".,!?"): v for k, v in cap_cfg.get("emphasis", {}).items()}
    standalone = len(cap_state["words"]) == 1 and cap_state["emphasis"]
    size = int(cap_cfg["size"] * (cap_cfg.get("emphasis_scale", 1.6) if standalone else 1.0))
    bx0, by0, bx1, by1 = box
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    while True:
        f = _font(cap_cfg.get("font"), int(size * scale), cap_cfg.get("font_variation"))
        sw = max(1, int(cap_cfg["stroke_width"] * scale * size / cap_cfg["size"]))
        widths = [d.textlength(l, font=f) for l in cap_state["lines"]]
        lh = int(size * cap_cfg["line_height"] * scale)
        tot_h = lh * len(cap_state["lines"])
        if (max(widths) + 2 * sw <= (bx1 - bx0) * scale and tot_h <= (by1 - by0) * scale) or size <= 24:
            break
        size -= 2
    cx = (bx0 + bx1) / 2 * scale
    y = (by0 + by1) / 2 * scale - tot_h / 2
    ops, bb = [], [1e9, 1e9, -1e9, -1e9]
    space = d.textlength(" ", font=f)
    for line, w in zip(cap_state["lines"], widths):
        x = cx - w / 2
        for word in line.split(" "):
            col = emph.get(word.lower().strip(".,!?"), cap_cfg["color"])
            ops.append({"xy": (x, y), "text": word, "fill": col})
            x += d.textlength(word, font=f) + space
        bb = [min(bb[0], cx - w / 2 - sw), min(bb[1], y - sw), max(bb[2], cx + w / 2 + sw), max(bb[3], y + lh + sw)]
        y += lh
    return {"ops": ops, "font": [cap_cfg.get("font"), int(size * scale), cap_cfg.get("font_variation")], "stroke": sw,
            "stroke_fill": cap_cfg["stroke"], "bbox": [round(v / scale, 1) for v in bb], "size": size}


def apply_post(img, post: dict | None):
    """(0.3) raster post-ops: perspective warp for low/high cameras (output->input sampling, no out-of-frame pixels)."""
    if not post or not post.get("warp"):
        return img
    from PIL import Image
    from .compose import warp_coeffs
    W, H = img.size
    co = warp_coeffs({"vertical": post["warp"]}, W, H)
    return img.transform((W, H), Image.Transform.PERSPECTIVE, co, resample=Image.Resampling.BICUBIC)


def draw_plate(img, plate: dict | None):
    if not plate:
        return img
    from PIL import Image, ImageDraw
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    col = plate.get("color", "#000000").lstrip("#")
    rgb = tuple(int(col[i:i + 2], 16) for i in (0, 2, 4))
    ImageDraw.Draw(ov).rounded_rectangle([int(v) for v in plate["box"]], radius=int(plate.get("radius", 24)),
                                         fill=rgb + (int(255 * float(plate.get("opacity", 0.55))),))
    return Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def cached_ok(p) -> bool:
    """(0.8) a cache entry is reused only if it is a complete PNG (signature + IEND); a truncated or corrupt file is a miss."""
    p = Path(p)
    try:
        if p.stat().st_size < 57:
            return False
        with open(p, "rb") as fh:
            if fh.read(8) != PNG_SIG:
                return False
            fh.seek(-12, 2)
            return fh.read(12)[4:8] == b"IEND"
    except OSError:
        return False


def _render_job(job):
    out, svg, cap, width, height = job[:5]
    post = job[5] if len(job) > 5 else None
    force = len(job) > 6 and job[6]
    if cached_ok(out) and not force:
        return out
    import cairosvg
    from PIL import Image, ImageDraw
    if svg is None:
        img = Image.new("RGB", (width, height), "black")
    else:
        png = cairosvg.svg2png(bytestring=svg, output_width=width, output_height=height)
        img = apply_post(Image.open(io.BytesIO(png)).convert("RGB"), post)
    if cap:
        img = draw_plate(img, cap.get("plate"))
        d = ImageDraw.Draw(img)
        f = _font(*cap["font"])
        for op in cap["ops"]:
            d.text(op["xy"], op["text"], font=f, fill=op["fill"], stroke_width=cap["stroke"], stroke_fill=cap["stroke_fill"])
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    import os
    tmp = Path(f"{out}.tmp{os.getpid()}.png")  # unique per worker process: parallel produces never share a temp file
    img.save(tmp, compress_level=3)
    if force and cached_ok(out) and sha_file(tmp) != sha_file(Path(out)):
        # (0.8) same key, different bytes: keep the cached reference (older runs point at it), park the new bytes
        dv = Path(out).parent.parent.parent / "frames_diverged" / f"{Path(out).stem}-{sha_file(tmp)[:12]}.png"
        dv.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dv)
        return {"frame": str(out), "diverged": str(dv)}
    tmp.replace(out)
    return out


def render_frames(jobs: list, workers: int = 0, force: bool = False, diverged: list | None = None) -> int:
    """Render missing frames (content-addressed). force=True re-renders every job (same key -> same bytes expected); a
    differing result is reported in `diverged` and never replaces the cached file. Corrupt cache files are re-rendered."""
    todo = [tuple(j[:5]) + ((j[5] if len(j) > 5 else None), True) for j in jobs] if force else [j for j in jobs if not cached_ok(j[0])]
    if todo:
        # (0.8) forkserver, not fork: forking a multi-threaded parent can deadlock the pool (reproduced: a second fork pool in
        # one process hung at 0 % CPU). The fork server is single-threaded and started once per process with the renderer
        # preloaded, so later pools fork cheaply from it.
        ctx = mp.get_context("forkserver")
        ctx.set_forkserver_preload(["storypipe.render", "cairosvg", "PIL.Image"])
        with ctx.Pool(workers or max(1, min(8, mp.cpu_count()))) as pool:
            for r in pool.imap_unordered(_render_job, todo, chunksize=2):
                if isinstance(r, dict) and diverged is not None:
                    diverged.append(r)
    return len(todo)


def png_size(p) -> tuple[int, int]:
    """Width / height from the PNG IHDR chunk (no decode)."""
    with open(p, "rb") as fh:
        head = fh.read(24)
    if head[:8] != PNG_SIG:
        raise StoryPipeError("FRAME_INVALID", f"{p} is not a PNG", stage="encode")
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def encode(frames: list[Path], audio: Path, out: Path, project, width: int, height: int) -> dict:
    """(0.8) FFmpeg reads the PNG sequence directly (image2 over an ordered symlink list) instead of Pillow decoding every
    frame into a rawvideo pipe: measured on EP001 r4 (512 frames) 2.39 s vs 4.97 s, framemd5 of the decoded video identical."""
    import os
    import tempfile
    fm, enc = project.fmt, project.data["encode"]
    afps, dfps = fm["animation_fps"], fm["delivery_fps"]
    if dfps % afps:
        raise StoryPipeError("BAD_FPS", "delivery_fps must be an integer multiple of animation_fps", stage="encode")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    with tempfile.TemporaryDirectory(prefix="sp-enc-") as td:
        for i, fp in enumerate(frames):
            if png_size(fp) != (width, height):
                raise StoryPipeError("FRAME_SIZE", f"{fp} is {png_size(fp)}", stage="encode")
            os.symlink(Path(fp).resolve(), Path(td) / f"{i:06d}.png")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(afps), "-start_number", "0",
               "-i", str(Path(td) / "%06d.png"), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-vf", f"fps={dfps}",
               "-c:v", "libx264", "-preset", enc["preset"], "-crf", str(enc["crf"]), "-pix_fmt", "yuv420p", "-profile:v", "high",
               "-c:a", "aac", "-b:a", enc["audio_bitrate"], "-ar", str(fm["sample_rate"]), "-ac", str(fm["audio_channels"]),
               "-movflags", "+faststart", str(tmp)]
        t0, c0 = time.perf_counter(), proc._child_cpu()
        p = subprocess.run(cmd, capture_output=True, text=True)
        proc.record(cmd, p.returncode, time.perf_counter() - t0, proc._child_cpu() - c0, p.stderr, note=f"image2 sequence, {len(frames)} frames")
    if p.returncode != 0:
        raise StoryPipeError("ENCODE_FAILED", p.stderr[-600:], stage="encode")
    tmp.replace(out)
    shown = [c if not c.startswith(td) else "<frame sequence>/" + Path(c).name for c in cmd[:-1]]
    return {"command": shown + [str(out)], "frames_in": len(frames), "input": "image2"}


def faststart(path: Path) -> bool:
    with open(path, "rb") as fh:
        pos = 0
        while True:
            fh.seek(pos)
            h = fh.read(8)
            if len(h) < 8:
                return False
            size = int.from_bytes(h[:4], "big")
            kind = h[4:8]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = int.from_bytes(fh.read(8), "big")
            if size < 8:
                return False
            pos += size


def verify_mp4(path: Path, expect: dict) -> dict:
    p = proc.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise StoryPipeError("FFPROBE_FAILED", p.stderr[-300:], stage="verify")
    info = json.loads(p.stdout)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dec = proc.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    num, den = map(int, v["avg_frame_rate"].split("/"))
    res = {"width": v["width"], "height": v["height"], "video_codec": v["codec_name"], "pix_fmt": v.get("pix_fmt"),
           "fps": round(num / den, 3) if den else None, "nb_frames": int(v.get("nb_frames", 0) or 0),
           "audio_codec": a and a["codec_name"], "sample_rate": a and int(a["sample_rate"]), "channels": a and a["channels"],
           "duration_s": round(float(info["format"]["duration"]), 3), "faststart": faststart(path),
           "decode_errors": dec.stderr.strip()[:500], "bytes": path.stat().st_size, "sha256": sha_file(path)}
    checks = {"resolution": (res["width"], res["height"]) == (expect["width"], expect["height"]),
              "h264": res["video_codec"] == "h264", "yuv420p": res["pix_fmt"] == "yuv420p",
              "fps": res["fps"] == expect["fps"], "aac": res["audio_codec"] == "aac",
              "sample_rate": res["sample_rate"] == expect["sample_rate"], "faststart": res["faststart"],
              "decode_clean": dec.returncode == 0 and not dec.stderr.strip(),
              "duration": abs(res["duration_s"] - expect["duration_s"]) < 0.1}
    res["checks"] = checks
    res["status"] = "pass" if all(checks.values()) else "fail"
    return res
