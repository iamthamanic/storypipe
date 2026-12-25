"""Onion-skin planning, triplet rendering, flipbooks, and registration pairs."""
from __future__ import annotations

from pathlib import Path

from .frames import ANIMQA_SCHEMA


def onion_skin_plan(tl: dict, window: int = 1, sequences: list[dict] | None = None) -> dict:
    """5.2 Onion-skin / off-peg review plan (pairs of frames to overlay). Does not invent landmarks."""
    seqs = sequences or [{"shot_id": s["shot_id"], "start": s["start_frame"], "end": s["end_frame"] - 1}
                         for s in tl.get("shots", [])]
    pairs = []
    for s in seqs:
        a, b = int(s["start"]), int(s["end"])
        for f in range(a, b + 1):
            for d in range(1, window + 1):
                if f - d >= a:
                    pairs.append({"prev": f - d, "curr": f, "shot_id": s.get("shot_id"),
                                  "note": "overlay prev under curr; compare silhouette — intentional motion vs off-peg drift"})
    return {"schema_version": ANIMQA_SCHEMA, "window": window, "pairs": pairs,
            "landmarks": "not_evaluated — supply anchor/landmark JSON per frame for alignment"}


def render_onion_skins(pairs: list[dict], frame_paths: dict, out_dir: Path, limit: int = 12) -> list[dict]:
    """Write real onion-skin PNG overlays (prev in red-tint, curr in cyan-tint) using Pillow."""
    try:
        from PIL import Image
        import numpy as np
    except ImportError:
        return [{"status": "not_evaluated", "reason": "Pillow unavailable"}]
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for pair in pairs[:limit]:
        pa, pb = frame_paths.get(pair["prev"]), frame_paths.get(pair["curr"])
        if not (pa and pb and Path(pa).is_file() and Path(pb).is_file()):
            continue
        a = np.asarray(Image.open(pa).convert("RGB"), dtype=np.float32)
        b = np.asarray(Image.open(pb).convert("RGB"), dtype=np.float32)
        if a.shape != b.shape:
            continue
        # classic onion: previous channel-biased red, current cyan
        blend = np.clip(0.45 * a * np.array([1.2, 0.4, 0.4]) + 0.55 * b * np.array([0.4, 1.0, 1.0]), 0, 255).astype("uint8")
        dest = out_dir / f"onion_{pair['prev']:04d}_{pair['curr']:04d}.png"
        Image.fromarray(blend).save(dest)
        # silhouette / frame diff
        da = np.asarray(Image.open(pa).convert("L"), dtype=np.int16)
        db = np.asarray(Image.open(pb).convert("L"), dtype=np.int16)
        diff = np.clip(np.abs(db - da) * 3, 0, 255).astype("uint8")
        ddest = out_dir / f"diff_{pair['prev']:04d}_{pair['curr']:04d}.png"
        Image.fromarray(diff).save(ddest)
        written.append({"prev": pair["prev"], "curr": pair["curr"], "onion": str(dest), "diff": str(ddest),
                        "mean_abs_delta": float(np.mean(np.abs(db - da)))})
    return written


def setup_segments(tl: dict, shot: str | None = None, frames: tuple | None = None, event: str | None = None) -> list[dict]:
    """Camera set-ups (shot start / cuts) clipped to a selection: shot id, frame range [a, b] or event '<shot>#<index>'.
    Onions, flipbooks, spacing and registration never cross a set-up boundary."""
    lo, hi = 0, int(tl.get("total_frames") or 0) - 1
    if event:
        sid, _, idx = event.partition("#")
        ev = next((e for e in tl.get("events", []) if e["shot_id"] == sid and str(e.get("index")) == idx), None)
        if ev is None:
            raise ValueError(f"event {event} not in timeline")
        lo, hi, shot = ev["start_frame"], ev["end_frame"] - 1, sid
    if frames:
        lo, hi = max(lo, int(frames[0])), min(hi, int(frames[1]))
    out = []
    for s in tl.get("shots", []):
        if shot and s["shot_id"] != shot:
            continue
        starts = [s["start_frame"]] + sorted(c["start_frame"] for c in tl.get("cuts", []) if c["shot_id"] == s["shot_id"])
        ends = starts[1:] + [s["end_frame"]]
        for i, (a, b) in enumerate(zip(starts, ends)):
            a2, b2 = max(a, lo), min(b - 1, hi, tl.get("black_from_frame", b) - 1)
            if a2 <= b2:
                out.append({"shot_id": s["shot_id"], "setup": i, "start": a2, "end": b2})
    return out


def onion_triplets(segments: list[dict], before: int = 1, after: int = 1) -> list[dict]:
    """prev / current / next frames inside one set-up (no onion over a hard cut)."""
    out = []
    for sg in segments:
        for f in range(sg["start"], sg["end"] + 1):
            prev = [f - d for d in range(1, before + 1) if f - d >= sg["start"]]
            nxt = [f + d for d in range(1, after + 1) if f + d <= sg["end"]]
            out.append({"shot_id": sg["shot_id"], "setup": sg["setup"], "curr": f, "prev": prev, "next": nxt})
    return out


def render_onion_triplets(trips: list[dict], frame_paths: dict, out_dir: Path, limit: int = 24) -> dict:
    """Onion = earlier frames tinted red, later frames green, current frame on top; plus |curr - prev| diff images.
    Missing frame files are listed, never skipped silently."""
    import numpy as np
    from PIL import Image
    out_dir.mkdir(parents=True, exist_ok=True)
    written, missing = [], []
    load = lambda f: np.asarray(Image.open(frame_paths[f]).convert("RGB"), dtype=np.float32)
    for t in trips[:limit]:
        need = [t["curr"]] + t["prev"] + t["next"]
        gone = [f for f in need if not (frame_paths.get(f) and Path(frame_paths[f]).is_file())]
        if gone:
            missing.append({"curr": t["curr"], "missing_frames": gone})
            continue
        cur = load(t["curr"])
        acc = cur * 0.5
        for k, f in enumerate(t["prev"]):
            acc += load(f) * np.array([1.0, 0.35, 0.35]) * (0.3 / (k + 1))
        for k, f in enumerate(t["next"]):
            acc += load(f) * np.array([0.35, 1.0, 0.35]) * (0.3 / (k + 1))
        dest = out_dir / f"onion3_{t['curr']:05d}.png"
        Image.fromarray(np.clip(acc / max(1e-6, 0.5 + 0.3 * sum(1 / (k + 1) for k in range(len(t['prev']))) + 0.3 * sum(1 / (k + 1) for k in range(len(t['next'])))) , 0, 255).astype("uint8")).save(dest)
        row = {"curr": t["curr"], "prev": t["prev"], "next": t["next"], "onion": str(dest)}
        if t["prev"]:
            d = np.abs(cur - load(t["prev"][0])).max(axis=2)
            ddest = out_dir / f"diff_{t['prev'][0]:05d}_{t['curr']:05d}.png"
            Image.fromarray(np.clip(d * 3, 0, 255).astype("uint8")).save(ddest)
            row.update(diff=str(ddest), changed_px=int((d > 0).sum()), mean_abs_delta=round(float(d.mean()), 4))
        written.append(row)
    return {"written": written, "missing": missing, "limit": limit, "selected": len(trips)}


def flipbook(segments: list[dict], frame_paths: dict, out_dir: Path, fps: float | None) -> list[dict]:
    """Ordered PNG sequence + looping GIF per set-up (flipping without a UI). Missing frames are listed and the loop is not
    written when any frame is missing (a gap would fake the timing)."""
    from PIL import Image
    out = []
    for sg in segments:
        d = out_dir / f"flip_{sg['shot_id']}_{sg['setup']}"
        d.mkdir(parents=True, exist_ok=True)
        fr = list(range(sg["start"], sg["end"] + 1))
        gone = [f for f in fr if not (frame_paths.get(f) and Path(frame_paths[f]).is_file())]
        row = {**sg, "dir": str(d), "frames": len(fr), "missing_frames": gone}
        if not gone:
            ims = []
            for i, f in enumerate(fr):
                im = Image.open(frame_paths[f]).convert("RGB")
                im.save(d / f"{i:05d}_f{f:05d}.png")
                ims.append(im.resize((max(1, im.width // 3), max(1, im.height // 3))))
            if fps and ims:
                ims[0].save(d / "loop.gif", save_all=True, append_images=ims[1:], duration=int(round(1000 / fps)), loop=0)
                row["loop"] = str(d / "loop.gif")
        out.append(row)
    return out


# ====================================================================== (0.7) off-peg registration and spacing
def register_pair(frame_paths: dict, frame_meta: dict, a: int, b: int, landmark: str, landmark2: str | None, out_dir: Path) -> dict:
    """Off-peg: align frame b onto frame a by its landmarks (translation; with a second landmark also rotation + scale) in
    output px, then overlay and diff. A rigid move disappears after registration; a contour / volume change remains.
    Missing landmark -> not_evaluated (no guessed peg)."""
    import numpy as np
    from PIL import Image
    la = ((frame_meta.get(str(a)) or frame_meta.get(a) or {}).get("landmarks_screen") or {})
    lb = ((frame_meta.get(str(b)) or frame_meta.get(b) or {}).get("landmarks_screen") or {})
    if landmark not in la or landmark not in lb or (landmark2 and (landmark2 not in la or landmark2 not in lb)):
        return {"pair": [a, b], "status": "not_evaluated", "reason": f"landmark {landmark}{'/' + landmark2 if landmark2 else ''} missing"}
    if not (frame_paths.get(a) and frame_paths.get(b) and Path(frame_paths[a]).is_file() and Path(frame_paths[b]).is_file()):
        return {"pair": [a, b], "status": "not_evaluated", "reason": "frame file missing"}
    A, B = Image.open(frame_paths[a]).convert("RGB"), Image.open(frame_paths[b]).convert("RGB")
    (ax, ay), (bx, by) = la[landmark][:2], lb[landmark][:2]
    rot, sc = 0.0, 1.0
    if landmark2:
        import math
        (ax2, ay2), (bx2, by2) = la[landmark2][:2], lb[landmark2][:2]
        va, vb = (ax2 - ax, ay2 - ay), (bx2 - bx, by2 - by)
        rot = math.degrees(math.atan2(va[1], va[0]) - math.atan2(vb[1], vb[0]))
        sc = (math.hypot(*va) or 1.0) / (math.hypot(*vb) or 1.0)
    # PIL affine maps output -> input: x_in = R^-1 (x_out - a) / sc + b
    import math
    r = math.radians(-rot)
    c, s = math.cos(r) / sc, math.sin(r) / sc
    coeffs = (c, -s, bx - c * ax + s * ay, s, c, by - s * ax - c * ay)
    Breg = B.transform(A.size, Image.Transform.AFFINE, coeffs, resample=Image.Resampling.BICUBIC)
    an, bn, rn = (np.asarray(x, dtype=np.int16) for x in (A, B, Breg))
    before, after = np.abs(an - bn).max(axis=2), np.abs(an - rn).max(axis=2)
    out_dir.mkdir(parents=True, exist_ok=True)
    over = np.clip(0.5 * an * np.array([1.2, 0.4, 0.4]) + 0.5 * rn * np.array([0.4, 1.0, 1.0]), 0, 255).astype("uint8")
    p1, p2 = out_dir / f"offpeg_{a:05d}_{b:05d}.png", out_dir / f"offpeg_diff_{a:05d}_{b:05d}.png"
    Image.fromarray(over).save(p1)
    Image.fromarray(np.clip(after * 3, 0, 255).astype("uint8")).save(p2)
    return {"pair": [a, b], "status": "evaluated", "landmarks": [landmark] + ([landmark2] if landmark2 else []),
            "registration": {"dx": round(ax - bx, 3), "dy": round(ay - by, 3), "rot_deg": round(rot, 4), "scale": round(sc, 5)},
            "changed_px_before": int((before > 16).sum()), "changed_px_after": int((after > 16).sum()),
            "overlay": str(p1), "residual_diff": str(p2),
            "note": "residual after registration = shape / contour change (not judged); rigid motion removed"}
