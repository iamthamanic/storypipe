"""Source-time edit list (E3): original stereo audio, optional crossfades, contiguous ranges play through."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from .. import proc
from ..errors import StoryPipeError
from .source import load_media

CURVES = ("triangle", "linear")


def edit_of(episode: dict | None, plan: dict | None = None) -> dict | None:
    if plan and plan.get("source_edit"):
        return plan["source_edit"]
    if episode and episode.get("source_edit"):
        return episode["source_edit"]
    return None


def crossfade_cfg(project, edit: dict) -> dict:
    proj = project.data.get("source_edit") or {}
    ms = edit.get("crossfade_ms", proj.get("crossfade_ms", 180))
    curve = edit.get("crossfade_curve", proj.get("crossfade_curve", "triangle"))
    hold = edit.get("hold_ms", proj.get("hold_ms", 0))
    if curve not in CURVES:
        raise StoryPipeError("EDIT_INVALID", f"crossfade_curve must be one of {CURVES}", stage="validate")
    if not (0 <= int(ms) <= 2000):
        raise StoryPipeError("EDIT_INVALID", f"crossfade_ms {ms} outside 0-2000", stage="validate")
    return {"crossfade_ms": int(ms), "crossfade_curve": curve, "hold_ms": int(hold)}


def resolve_blocks(episode: dict, edit: dict, media_probe: dict) -> list[dict]:
    by_id = {b["id"]: b for b in episode["blocks"]}
    rows = edit.get("blocks") or []
    if not rows:
        raise StoryPipeError("EDIT_INVALID", "source_edit.blocks is empty", stage="validate")
    seen = set()
    out = []
    dur = float(media_probe.get("duration_s") or 0)
    for i, row in enumerate(rows):
        bid = row.get("id")
        if bid not in by_id:
            raise StoryPipeError("EDIT_INVALID", f"source_edit block '{bid}' is not a plan block", stage="validate")
        if bid in seen:
            raise StoryPipeError("EDIT_INVALID", f"duplicate source_edit block '{bid}'", stage="validate")
        seen.add(bid)
        t0, t1 = float(row["source_in_s"]), float(row["source_out_s"])
        if not (0 <= t0 < t1):
            raise StoryPipeError("EDIT_INVALID", f"{bid}: source_in_s/source_out_s must satisfy 0 <= in < out", stage="validate")
        if dur and t1 > dur + 0.05:
            raise StoryPipeError("EDIT_INVALID", f"{bid}: source_out_s {t1} exceeds media duration {dur}", stage="validate")
        crops = list(row.get("crops") or [{"at_s": 0.0, "x": 0, "y": 0}])
        crops = sorted(crops, key=lambda c: float(c.get("at_s", 0)))
        out.append({"id": bid, "index": i, "source_in_s": t0, "source_out_s": t1,
                    "duration_s": t1 - t0, "crops": crops, "line_ids": [ln["id"] for ln in by_id[bid]["lines"]]})
    missing = [b["id"] for b in episode["blocks"] if b["id"] not in seen]
    if missing:
        raise StoryPipeError("EDIT_INVALID", f"plan blocks missing from source_edit: {missing}", stage="validate")
    return out


def contiguous(a: dict, b: dict, tol_s: float = 1e-3) -> bool:
    return abs(a["source_out_s"] - b["source_in_s"]) <= tol_s


def schedule(blocks: list[dict], sr: int, crossfade_ms: int) -> list[dict]:
    """Place blocks on the output sample clock. Crossfade shortens the join; contiguous source ranges do not."""
    t = 0
    xf_default = int(round(crossfade_ms * sr / 1000))
    placed = []
    for i, b in enumerate(blocks):
        n = int(round(b["duration_s"] * sr))
        xf = 0
        if i + 1 < len(blocks) and not contiguous(b, blocks[i + 1]):
            xf = min(xf_default, n // 2, int(round(blocks[i + 1]["duration_s"] * sr)) // 2)
        placed.append({**b, "start_sample": t, "samples": n, "crossfade_out": xf,
                       "source_in_sample": int(round(b["source_in_s"] * sr))})
        t += n - xf
    return placed


def total_samples(placed: list[dict], hold_ms: int, sr: int, fps: int) -> tuple[int, int]:
    if not placed:
        raise StoryPipeError("EDIT_INVALID", "no source blocks", stage="compile")
    last = placed[-1]
    content = last["start_sample"] + last["samples"] + int(round(hold_ms * sr / 1000))
    step = sr // fps
    frames = -(-content // step)
    return frames * step, frames


def extract_stereo(src: Path, dst: Path, sr: int) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    p = proc.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                  "-vn", "-ac", "2", "-ar", str(sr), "-c:a", "pcm_s16le", str(dst)],
                 capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise StoryPipeError("SOURCE_AUDIO", p.stderr.strip()[-400:], stage="voice")
    return dst


def read_stereo(path: Path):
    a, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    elif a.shape[1] > 2:
        a = a[:, :2]
    return a, sr


def write_stereo(path: Path, a: np.ndarray, sr: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(a, -1, 1), sr, subtype="PCM_16")


def slice_block(full: np.ndarray, sr: int, block: dict) -> np.ndarray:
    s0 = int(round(block["source_in_s"] * sr))
    s1 = int(round(block["source_out_s"] * sr))
    if s0 < 0 or s1 > len(full) + sr // 10:
        raise StoryPipeError("EDIT_RANGE", f"{block['id']}: source range outside extracted audio", stage="voice")
    s1 = min(s1, len(full))
    clip = full[s0:s1]
    need = int(round(block["duration_s"] * sr))
    if len(clip) < need:
        clip = np.pad(clip, ((0, need - len(clip)), (0, 0)))
    return clip[:need]


def mix_blocks(clips: list[np.ndarray], placed: list[dict], total: int, curve: str) -> np.ndarray:
    """Sum blocks onto the output bus. Crossfades use complementary amplitude ramps; contiguous joins are hard."""
    bus = np.zeros((total, 2), dtype=np.float32)
    for i, (clip, blk) in enumerate(zip(clips, placed)):
        s0 = int(blk["start_sample"])
        n = min(len(clip), max(0, total - s0))
        if n <= 0:
            continue
        g = np.ones(n, dtype=np.float32)
        xf_in = int(placed[i - 1].get("crossfade_out") or 0) if i else 0
        xf_out = int(blk.get("crossfade_out") or 0)
        if xf_in:
            k = min(xf_in, n)
            g[:k] *= np.linspace(0.0, 1.0, k, dtype=np.float32)
        if xf_out:
            k = min(xf_out, n)
            g[-k:] *= np.linspace(1.0, 0.0, k, dtype=np.float32)
        bus[s0:s0 + n] += clip[:n] * g[:, None]
    return bus


def prepare_source_audio(library, project, media_id: str, cache: Path) -> tuple[dict, Path, np.ndarray, int]:
    entry, path = load_media(library, media_id)
    sr = int(project.fmt["sample_rate"])
    wav = cache / "source" / f"{entry['sha256'][:16]}_{sr}.wav"
    if not wav.is_file():
        extract_stereo(path, wav, sr)
    audio, got_sr = read_stereo(wav)
    if got_sr != sr:
        raise StoryPipeError("SOURCE_AUDIO", f"extracted sample rate {got_sr} != {sr}", stage="voice")
    return entry, path, audio, sr
