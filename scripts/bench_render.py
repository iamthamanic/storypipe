"""Renderer / encoder comparison on the identical composed SVGs and frames of a finished run (FR-030). Usage:

    python scripts/bench_render.py --project <series> --run <run dir> --frames 40 --resvg <path to resvg> --out bench_render.json

1. SVG raster: CairoSVG (the engine path, in-process) vs resvg (CLI, one process per frame as a drop-in would need) on the same
   composed SVGs (sampled evenly; frames whose SVG contains <text> reported separately), same output size. Per frame: seconds,
   max channel difference, pixels differing by more than 16.
2. Encode: the engine's rawvideo pipe (Pillow decode -> ffmpeg stdin) vs ffmpeg image2 reading the PNG sequence directly,
   same codec settings, 3 repetitions each; equality of the decoded video frames (framemd5) is reported.
No engine code is switched by this script; it only measures."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import tempfile
import time
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--resvg")
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args(argv)
    import cairosvg
    import numpy as np
    from PIL import Image
    from storypipe.compose import compose_svg, frame_camera
    from storypipe.library import Library
    from storypipe.project import Project
    from storypipe.timeline import frame_state
    run, proj = Path(a.run).resolve(), Project.load(a.project)
    lib = Library(proj.path("library"), proj)
    plan, tl = json.loads((run / "plan.json").read_text()), json.loads((run / "timeline.json").read_text())
    fdoc = json.loads((run / "frames.json").read_text())
    W, H = fdoc["width"], fdoc["height"]
    content = [f for f in range(tl["black_from_frame"])]
    pick = [content[round(i * (len(content) - 1) / max(1, a.frames - 1))] for i in range(a.frames)]
    cams, rows = {}, []
    tmp = Path(tempfile.mkdtemp())
    for f in pick:
        st = frame_state(tl, plan, f)
        sh, cam = frame_camera(plan["shots"][st["shot_index"]], st, proj, lib, cams, tl=tl, plan=plan)
        svg = compose_svg(sh, st, cam, proj, lib, None)
        sp = tmp / f"f{f:05d}.svg"
        sp.write_bytes(svg)
        t0 = time.perf_counter()
        ca = cairosvg.svg2png(bytestring=svg, output_width=W, output_height=H)
        tc = time.perf_counter() - t0
        row = {"frame": f, "text": b"<text" in svg, "svg_bytes": len(svg), "cairosvg_s": round(tc, 4)}
        if a.resvg:
            rp = tmp / f"f{f:05d}.resvg.png"
            t0 = time.perf_counter()
            p = subprocess.run([a.resvg, "-w", str(W), "-h", str(H), str(sp), str(rp)], capture_output=True, text=True)
            row["resvg_s"] = round(time.perf_counter() - t0, 4)
            if p.returncode == 0 and rp.is_file():
                A = np.asarray(Image.open(io.BytesIO(ca)).convert("RGBA"), dtype=np.int16)
                B = np.asarray(Image.open(rp).convert("RGBA"), dtype=np.int16)
                d = np.abs(A - B).max(axis=2) if A.shape == B.shape else None
                row.update(max_diff=int(d.max()) if d is not None else None, px_gt16=int((d > 16).sum()) if d is not None else None,
                           px_gt16_share=round(float((d > 16).mean()), 5) if d is not None else None)
            else:
                row["resvg_error"] = (p.stderr or "")[-200:]
        rows.append(row)
    summ = {}
    for key in ("cairosvg_s", "resvg_s"):
        v = sorted(r[key] for r in rows if key in r)
        if v:
            summ[key] = {"median": v[len(v) // 2], "total": round(sum(v), 3)}
    for grp, sel in (("text_frames", True), ("no_text_frames", False)):
        g = [r for r in rows if r["text"] == sel and r.get("px_gt16") is not None]
        if g:
            summ[grp] = {"n": len(g), "max_diff_max": max(r["max_diff"] for r in g), "px_gt16_share_max": max(r["px_gt16_share"] for r in g)}
    # ---- encode
    from storypipe.render import encode
    frames = [proj.path("cache") / p for p in fdoc["frames"]]
    mix = run / "audio" / "mix.wav"
    enc = {"rawvideo_pipe_s": [], "image2_s": []}
    seq = tmp / "seq"
    seq.mkdir()
    for i, fp in enumerate(frames):
        (seq / f"{i:06d}.png").symlink_to(fp)
    e, fm = proj.data["encode"], proj.fmt
    for r in range(a.reps):
        t0 = time.perf_counter()
        encode(frames, mix, tmp / f"raw{r}.mp4", proj, W, H)
        enc["rawvideo_pipe_s"].append(round(time.perf_counter() - t0, 3))
        t0 = time.perf_counter()
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fm["animation_fps"]), "-i", str(seq / "%06d.png"),
               "-i", str(mix), "-map", "0:v", "-map", "1:a", "-vf", f"fps={fm['delivery_fps']}", "-c:v", "libx264", "-preset", e["preset"],
               "-crf", str(e["crf"]), "-pix_fmt", "yuv420p", "-profile:v", "high", "-c:a", "aac", "-b:a", e["audio_bitrate"],
               "-ar", str(fm["sample_rate"]), "-ac", str(fm["audio_channels"]), "-movflags", "+faststart", str(tmp / f"img{r}.mp4")]
        subprocess.run(cmd, check=True)
        enc["image2_s"].append(round(time.perf_counter() - t0, 3))
    md5 = lambda p: hashlib.sha256(subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v", "-f", "framemd5", "-"],
                                                  capture_output=True).stdout).hexdigest()
    enc["decoded_video_identical"] = md5(tmp / "raw0.mp4") == md5(tmp / "img0.mp4")
    enc["median"] = {k: sorted(v)[len(v) // 2] for k, v in enc.items() if isinstance(v, list)}
    enc["frames"] = len(frames)
    out = {"run": str(run), "size": [W, H], "sampled_frames": len(rows), "raster": {"summary": summ, "rows": rows}, "encode": enc,
           "resvg": a.resvg and subprocess.run([a.resvg, "--version"], capture_output=True, text=True).stdout.strip()}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({"raster": summ, "encode": {k: enc[k] for k in ("median", "decoded_video_identical", "frames")}}, indent=1))


if __name__ == "__main__":
    main()
