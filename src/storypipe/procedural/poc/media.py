"""Three.js renderer locator, CairoSVG/FFmpeg helpers, crops, contact sheets."""
from __future__ import annotations

from ..scene import S2_CAMERA_DOC

import json
import os
import shutil
import subprocess
from pathlib import Path

from ...util import sha_file


VIEWS = ("front", "side", "q34")
PRIMARY_VIEW = "q34"  # matches S2 three_quarter_right for grip judgment


def _three_renderer_path() -> Path | None:
    """Prefer in-repo experimental module; fall back to private checkout."""
    here = Path(__file__).resolve()
    # src/storypipe/procedural/poc.py → repo root
    repo = here.parents[4]
    candidates = [
        repo / "experimental/procedural-hand-three/src/render.mjs",
        Path.home() / "storypipe-private/procedural-hand-three/src/render.mjs",
    ]
    env = os.environ.get("STORYPIPE_THREE_RENDERER")
    if env:
        candidates.insert(0, Path(env))
    for p in candidates:
        if p.is_file():
            return p
    return None


THREE_RENDERER = _three_renderer_path()  # may be None until experimental install


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return sha_file(path)


def _cairosvg_png(svg: str, dest: Path, scale: float = 1.0) -> None:
    import cairosvg
    cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(dest), scale=scale)


def _ffmpeg_mp4(frames_glob: Path, pattern: str, dest: Path, fps: int) -> Path | None:
    if not shutil.which("ffmpeg"):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        [
            "ffmpeg", "-y", "-framerate", str(fps),
            "-i", str(frames_glob / pattern),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(dest),
        ],
        capture_output=True, text=True,
    )
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    (dest.parent / f"{dest.stem}_ffmpeg_stderr.txt").write_text(r.stderr or r.stdout or "", encoding="utf-8")
    return None


def _extract_s2_frames(s2_mp4: Path, out_dir: Path, fps: int = 24) -> dict[str, Path]:
    """Extract S2 keyframes (contact / hold / place) for side-by-side sheets."""
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = S2_CAMERA_DOC["key_frames"]
    mapping = {
        "contact": ("contact_f034.png", keys["contact"]),
        "hold": ("hold_f042.png", keys["lift"]),  # first clear lift/hold pose
        "lift_chest": ("lift_f058.png", keys["lift_chest"]),
        "place": ("place_f094.png", keys["place"]),
        "grip_closed": ("grip_closed_f037.png", keys["grip_closed"]),
    }
    paths: dict[str, Path] = {}
    for name, (fname, frame_i) in mapping.items():
        dest = out_dir / fname
        # -update 1 for single still; seek by frame index
        t = float(frame_i) / float(fps)
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", f"{t:.6f}", "-i", str(s2_mp4),
                "-frames:v", "1", "-update", "1", str(dest),
            ],
            capture_output=True, check=False,
        )
        if dest.is_file():
            paths[name] = dest
    return paths


def _s2_grip_crop(s2_png: Path, frame_i: int, dest: Path,
                  frame_meta_path: Path | None = None) -> Path:
    """Crop S2 frame around hand+bottle using frame_meta screen/design boxes."""
    from PIL import Image

    meta_path = frame_meta_path or (
        Path.home()
        / "storypipe-private/evidence-0.8.1-rig2/deliverables/S2_GRAB_24fps_reports/frame_meta.json"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not meta_path.is_file() or not s2_png.is_file():
        shutil.copy2(s2_png, dest)
        return dest
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    fr = (meta.get("frames") or {}).get(str(frame_i)) or {}
    im = Image.open(s2_png).convert("RGBA")
    W, H = im.size
    boxes = []
    bottle = ((fr.get("prop_states") or {}).get("bottle") or {})
    if bottle.get("box_screen"):
        boxes.append(list(bottle["box_screen"]))
    hb = (fr.get("hands") or {}).get("h:right_hand") or (fr.get("hands") or {}).get("h:hand_r")
    if hb:
        hb = list(hb)
        if hb[3] > H:  # design 1080×1920 → delivery
            hb = [c * W / 1080.0 if i % 2 == 0 else c * H / 1920.0 for i, c in enumerate(hb)]
        boxes.append(hb)
    if not boxes:
        shutil.copy2(s2_png, dest)
        return dest
    pad = 40
    x0 = max(0, int(min(b[0] for b in boxes) - pad))
    y0 = max(0, int(min(b[1] for b in boxes) - pad))
    x1 = min(W, int(max(b[2] for b in boxes) + pad))
    y1 = min(H, int(max(b[3] for b in boxes) + pad))
    if x1 - x0 < 120:
        x1 = min(W, x0 + 120)
    if y1 - y0 < 120:
        y1 = min(H, y0 + 120)
    im.crop((x0, y0, x1, y1)).save(dest)
    return dest


def _phase_index(clip, phase: str) -> int:
    for i, st in enumerate(clip):
        if st.phase == phase:
            return i
    return len(clip) // 2


def _side_by_side(poc_png: Path, s2_png: Path, dest: Path, *, label_poc: str, label_s2: str) -> None:
    from PIL import Image, ImageDraw, ImageFont

    a = Image.open(poc_png).convert("RGBA")
    b = Image.open(s2_png).convert("RGBA")
    # Match heights for fair compare; letterbox widths
    th = 480
    def fit(im):
        scale = th / im.height
        return im.resize((max(1, int(im.width * scale)), th), Image.Resampling.LANCZOS)

    a, b = fit(a), fit(b)
    pad = 16
    header = 36
    w = a.width + b.width + pad * 3
    h = th + header + pad * 2
    canvas = Image.new("RGB", (w, h), (247, 244, 239))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 18)
        font_s = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 14)
    except OSError:
        font = ImageFont.load_default()
        font_s = font
    draw.text((pad, 10), label_poc, fill=(48, 44, 50), font=font)
    draw.text((pad * 2 + a.width, 10), label_s2, fill=(48, 44, 50), font=font)
    canvas.paste(a, (pad, header + pad), a)
    canvas.paste(b, (pad * 2 + a.width, header + pad), b)
    draw.text((pad, h - 22), "PoC (procedural)  |  S2 glyph pipeline — judge grip, not pixel match",
              fill=(80, 76, 82), font=font_s)
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest)


def _contact_sheet(pairs: list[tuple[str, Path, Path]], dest: Path) -> None:
    """3-row sheet: contact / hold / place — PoC | S2."""
    from PIL import Image

    rows = []
    labels = []
    for label, poc, s2 in pairs:
        if not poc.is_file() or not s2.is_file():
            continue
        tmp = dest.parent / f"_row_{label}.png"
        _side_by_side(poc, s2, tmp, label_poc=f"PoC {label}", label_s2=f"S2 {label}")
        rows.append(Image.open(tmp).convert("RGB"))
        labels.append(label)
    if not rows:
        return
    w = max(r.width for r in rows)
    h = sum(r.height for r in rows)
    sheet = Image.new("RGB", (w, h), (247, 244, 239))
    y = 0
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height
    sheet.save(dest)
    for label in labels:
        p = dest.parent / f"_row_{label}.png"
        if p.is_file():
            p.unlink()


def _engine_tip_sha() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[4],
            capture_output=True, text=True, check=False,
        )
        return (r.stdout or "").strip() or "unknown"
    except OSError:
        return "unknown"
