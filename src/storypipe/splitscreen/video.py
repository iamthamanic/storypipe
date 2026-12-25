"""Video layer from source media (E4): frames locked to the same source range as the audio."""
from __future__ import annotations

from pathlib import Path

from .. import proc
from ..errors import StoryPipeError
from .source import load_media


def extract_frames(src: Path, out_dir: Path, fps: int) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    marker = out_dir / "_done"
    if not marker.is_file():
        p = proc.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                      "-vf", f"fps={fps}", "-start_number", "0", str(out_dir / "%06d.png")],
                     capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            raise StoryPipeError("SOURCE_VIDEO", p.stderr.strip()[-400:], stage="render")
        marker.write_text("ok", encoding="utf-8")
    frames = sorted(out_dir.glob("[0-9]*.png"))
    if not frames:
        raise StoryPipeError("SOURCE_VIDEO", f"no frames extracted from {src.name}", stage="render")
    return frames


def prepare_frames(library, media_id: str, cache: Path, fps: int) -> tuple[dict, list[Path]]:
    entry, path = load_media(library, media_id)
    if not (entry.get("probe") or {}).get("has_video"):
        raise StoryPipeError("SOURCE_VIDEO", f"source media '{media_id}' has no video stream", stage="render")
    frames = extract_frames(path, cache / "source" / f"{entry['sha256'][:16]}_f{fps}", fps)
    return entry, frames


def crop_at(block: dict, t_in_block: float, src_w: int, src_h: int, dst_w: int, dst_h: int) -> dict:
    crops = block.get("crops") or [{"at_s": 0.0, "x": 0, "y": 0}]
    cur = crops[0]
    for c in crops:
        if float(c.get("at_s", 0)) <= t_in_block + 1e-9:
            cur = c
        else:
            break
    w = int(cur.get("w") or dst_w)
    h = int(cur.get("h") or dst_h)
    x = int(cur.get("x") or 0)
    y = int(cur.get("y") or 0)
    x = max(0, min(x, max(0, src_w - 1)))
    y = max(0, min(y, max(0, src_h - 1)))
    w = max(1, min(w, src_w - x))
    h = max(1, min(h, src_h - y))
    return {"x": x, "y": y, "w": w, "h": h}


def source_frame_index(block: dict, t_in_block: float, fps: int, n_frames: int) -> int:
    t = block["source_in_s"] + max(0.0, t_in_block)
    idx = int(round(t * fps))
    return max(0, min(n_frames - 1, idx))


def live_image(frames: list[Path], block: dict, t_in_block: float, fps: int, dst_w: int, dst_h: int):
    from PIL import Image
    idx = source_frame_index(block, t_in_block, fps, len(frames))
    im = Image.open(frames[idx]).convert("RGB")
    box = crop_at(block, t_in_block, im.width, im.height, dst_w, dst_h)
    crop = im.crop((box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]))
    if crop.size != (dst_w, dst_h):
        crop = crop.resize((dst_w, dst_h), Image.Resampling.BICUBIC)
    return crop, idx, box
