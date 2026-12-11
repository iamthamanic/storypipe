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
from .util import sha_bytes, sha_file, sha_json

RENDERER_VERSION = "frame-r1"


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
        except Exception:
            pass
    return f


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


def _render_job(job):
    out, svg, cap, width, height = job[:5]
    force = len(job) > 5 and job[5]
    if Path(out).is_file() and not force:
        return out
    import cairosvg
    from PIL import Image, ImageDraw
    if svg is None:
        img = Image.new("RGB", (width, height), "black")
    else:
        png = cairosvg.svg2png(bytestring=svg, output_width=width, output_height=height)
        img = Image.open(io.BytesIO(png)).convert("RGB")
    if cap:
        d = ImageDraw.Draw(img)
        f = _font(*cap["font"])
        for op in cap["ops"]:
            d.text(op["xy"], op["text"], font=f, fill=op["fill"], stroke_width=cap["stroke"], stroke_fill=cap["stroke_fill"])
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(out) + ".tmp.png")
    img.save(tmp, compress_level=3)
    tmp.replace(out)
    return out


def render_frames(jobs: list, workers: int = 0, force: bool = False) -> int:
    """Render missing frames (content-addressed). force=True re-renders every job (same key -> same bytes expected)."""
    todo = [tuple(j[:5]) + (True,) for j in jobs] if force else [j for j in jobs if not Path(j[0]).is_file()]
    if todo:
        ctx = mp.get_context("fork")
        with ctx.Pool(workers or max(1, min(8, mp.cpu_count()))) as pool:
            for _ in pool.imap_unordered(_render_job, todo, chunksize=2):
                pass
    return len(todo)


def encode(frames: list[Path], audio: Path, out: Path, project, width: int, height: int) -> dict:
    from PIL import Image
    fm, enc = project.fmt, project.data["encode"]
    afps, dfps = fm["animation_fps"], fm["delivery_fps"]
    if dfps % afps:
        raise StoryPipeError("BAD_FPS", "delivery_fps must be an integer multiple of animation_fps", stage="encode")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
           "-r", str(afps), "-i", "-", "-i", str(audio), "-map", "0:v", "-map", "1:a", "-vf", f"fps={dfps}",
           "-c:v", "libx264", "-preset", enc["preset"], "-crf", str(enc["crf"]), "-pix_fmt", "yuv420p", "-profile:v", "high",
           "-c:a", "aac", "-b:a", enc["audio_bitrate"], "-ar", str(fm["sample_rate"]), "-ac", str(fm["audio_channels"]),
           "-movflags", "+faststart", str(tmp)]
    t0, c0 = time.perf_counter(), proc._child_cpu()
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for fp in frames:
            im = Image.open(fp).convert("RGB")
            if im.size != (width, height):
                raise StoryPipeError("FRAME_SIZE", f"{fp} is {im.size}", stage="encode")
            p.stdin.write(im.tobytes())
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode()
    rc = p.wait()
    proc.record(cmd, rc, time.perf_counter() - t0, proc._child_cpu() - c0, err, note=f"rawvideo stdin, {len(frames)} frames")
    if rc != 0:
        raise StoryPipeError("ENCODE_FAILED", err[-600:], stage="encode")
    tmp.replace(out)
    return {"command": cmd[:-1] + [str(out)], "frames_in": len(frames)}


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
