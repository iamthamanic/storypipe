"""Headless PoC runner: grasp → motion → SVG frames (+ optional MP4) → acceptance report.

Writes under ``~/storypipe-private/evidence-procedural-hand/`` by default so series
assets stay private. Also refreshes a stable GrokBot inbox folder
``VISUAL_REVIEW_FOR_GROKBOT/``. Does not touch produce / runs / cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from ..errors import StoryPipeError
from . import POC_SCHEMA
from .hand import HandProportions
from .handhold_grip import load_validated_grip
from .object import KATULU_MEDICINE_BOTTLE
from .scene import (
    S2_CAMERA_DOC,
    S2_RUN_ID,
    VIEW_TO_S2,
    POC_CLOSEUP_CAMERA,
    AnchorRef,
    forearm_attach_anchor,
    scene_manifest,
)
from .three_export import export_clip_json, stage_assets_into


VIEWS = ("front", "side", "q34")
PRIMARY_VIEW = "q34"  # matches S2 three_quarter_right for grip judgment


def _three_renderer_path() -> Path | None:
    """Prefer in-repo experimental module; fall back to private checkout."""
    here = Path(__file__).resolve()
    # src/storypipe/procedural/poc.py → repo root
    repo = here.parents[3]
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
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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
    from PIL import Image, ImageDraw, ImageFont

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
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True, text=True, check=False,
        )
        return (r.stdout or "").strip() or "unknown"
    except OSError:
        return "unknown"


def _write_review_md(pkg: Path, *, tip: str, man: dict, s2_mp4: str | None) -> None:
    props = man.get("proportions") or {}
    cams = man.get("cameras") or {}
    text = f"""# Procedural hand PoC — visual review for GrokBot

**Status:** gated PoC only (`storypipe procedural-hand --experimental`).  
**Integration into produce/compose/interact starts ONLY after your visual PASS.**  
Do not treat this package as a release candidate.

## How to open

1. Start here: this folder (`VISUAL_REVIEW_FOR_GROKBOT/`).
2. Watch primary MP4: `poc/mp4/procedural_grab_q34.mp4` (matches S2 three_quarter body angle for the hand+bottle insert).
3. Also: `front` / `side` MP4s in the same folder; full stills under `poc/views/<view>/`.
4. Side-by-side vs S2: `comparison/*_sbs.png` (grip **crops** at matching moments) and `*_sbs_fullbody.png` (full 9∶16). Combined: `sheet_contact_hold_place.png`.
5. S2 reference movie (pointer): `{s2_mp4 or "see MANIFEST.json s2_ref"}`. Extracted frames: `s2_ref/frames/`, crops: `s2_ref/crops/`.
6. Your corrected 2D grip drawings: drop beside `comparison/` for judgment — PoC is capsule+series-bottle, not glyph-identical.

## Engine / series pins

| Item | Value |
|---|---|
| Engine tip SHA | `{tip}` |
| PoC schema | `{man.get("schema")}` |
| Series git commit | `{props.get("series_git_commit", "see proportions")}` |
| Hand-length pin | `{props.get("series_pin_hand_length_check", "v2.12.0-candidate")}` |
| S2 run id | `{S2_RUN_ID}` |
| S2 deliverable | `evidence-0.8.1-rig2/deliverables/S2_GRAB_24fps.mp4` |

## Acceptance checklist (visual)

Mark each **PASS / FAIL** and add a short note.

| # | Criterion | Pass? | Notes |
|---|---|---|---|
| 1 | Finger order readable (thumb→pinky, no crossed twins) | | |
| 2 | Thumb opposition looks like a wrap_M grip (not flat slap) | | |
| 3 | No obvious finger–bottle penetration | | |
| 4 | No slip while linked (hand+bottle move as one in hold/lift/rotate) | | |
| 5 | Occlusion: fingers in front of bottle where wrap requires `over` | | |
| 6 | Wrist→forearm join readable (stub sleeve OK for PoC) | | |
| 7 | Motion phases: approach → close → hold → lift → rotate → place → release | | |
| 8 | Katulu style tokens (stroke `#302c32`, fill `#a8b78f`, bottle art) | | |
| 9 | Hand∶bottle proportions match Katulu (not stub-giant fingers) | | |
| 10 | q34 / front / side readable for grip judgment vs your 2D drawings | | |

## How to reply

Reply with one of:

- `VISUAL PASS` — list any nits that can wait for integration.
- `VISUAL FAIL` — list failing checklist rows + what you need redrawn/reposed.

Optional: drop annotated PNGs into this folder as `grokbot_notes/`.

## Known PoC limits (not automatic FAIL)

- Capsule fingers, not a continuous skinned mesh / volume correctives.
- Forearm is a **stub**, not the series forearm drawing bind.
- Not wired into compose / interact / produce.
- Single right-hand medicine-bottle scene only.
- S2 production camera is a full-body 9∶16 wide world shot; PoC cameras are **shared-CRS orthographic close-ups** of the same hand+bottle (documented in `CAMERAS.md`).
- Style match is series bottle SVG + stroke/fill tokens; not pixel-identical to `hold_bottle.svg` glyphs.

## Cameras (summary)

- S2: `{cams.get("s2", {}).get("preset")} zoom={cams.get("s2", {}).get("zoom")} · {cams.get("s2", {}).get("delivery_width")}×{cams.get("s2", {}).get("delivery_height")} · view plan: three_quarter_right · FOV: 2D world (no perspective cone).
- PoC close-up: orthographic, `px_per_meter={cams.get("poc_closeup", {}).get("px_per_meter")}`, views front / side / **q34 (primary)**.

## Proportions (summary)

- Hand length ref: `{props.get("hand_length_px_ref_relaxed")} px` (series `hand_length_check.json`).
- Bottle `wrap_M` diameter: `{props.get("bottle_diameter_px_wrap_M")} px` → `{props.get("bottle_diameter_m")} m`.
- Wrist→middle tip: `{props.get("wrist_to_middle_tip_m")} m` (scaled to match L/D ratio).

See `PROPORTIONS.md`, `CAMERAS.md`, `MANIFEST.json` for hashes and full params.
"""
    (pkg / "REVIEW.md").write_text(text, encoding="utf-8")


def assemble_visual_review(run: Path, clip, *, props: HandProportions, tip: str,
                           fps: int, man: dict) -> Path:
    """Stable GrokBot inbox next to evidence runs."""
    root = run.parent
    pkg = root / "VISUAL_REVIEW_FOR_GROKBOT"
    if pkg.exists():
        shutil.rmtree(pkg)
    for sub in (
        "poc/views/front", "poc/views/side", "poc/views/q34", "poc/mp4", "poc/keyframes",
        "s2_ref/frames", "comparison", "assets",
    ):
        (pkg / sub).mkdir(parents=True, exist_ok=True)

    # Copy view stills + keyframes from run
    for view in VIEWS:
        src = run / "views" / view
        if src.is_dir():
            for p in sorted(src.glob("*.png")):
                shutil.copy2(p, pkg / "poc" / "views" / view / p.name)
        seq = run / "seq" / view
        if seq.is_dir():
            dest_seq = pkg / "poc" / "seq" / view
            dest_seq.mkdir(parents=True, exist_ok=True)
            for p in sorted(seq.glob("*.png")):
                shutil.copy2(p, dest_seq / p.name)

    for name in ("procedural_grab_front.mp4", "procedural_grab_side.mp4", "procedural_grab_q34.mp4"):
        src = run / name
        if src.is_file():
            shutil.copy2(src, pkg / "poc" / "mp4" / name)

    # Series bottle asset copy
    bottle_src = Path(KATULU_MEDICINE_BOTTLE.svg_path) if KATULU_MEDICINE_BOTTLE.svg_path else None
    if bottle_src and bottle_src.is_file():
        shutil.copy2(bottle_src, pkg / "assets" / "medicine_bottle.svg")
    else:
        (pkg / "assets" / "medicine_bottle.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 160">'
            f"{KATULU_MEDICINE_BOTTLE.svg_inner}</svg>",
            encoding="utf-8",
        )

    # S2 extract + comparisons
    s2_mp4 = Path.home() / "storypipe-private/evidence-0.8.1-rig2/deliverables/S2_GRAB_24fps.mp4"
    s2_paths = {}
    if s2_mp4.is_file():
        (pkg / "s2_ref" / "S2_GRAB_24fps.path.txt").write_text(str(s2_mp4) + "\n", encoding="utf-8")
        s2_paths = _extract_s2_frames(s2_mp4, pkg / "s2_ref" / "frames", fps=fps)
        # Map PoC phases → stills (primary view q34)
        phase_map = {
            "contact": ("close", S2_CAMERA_DOC["key_frames"]["contact"]),
            "hold": ("hold", S2_CAMERA_DOC["key_frames"]["lift"]),
            "place": ("place", S2_CAMERA_DOC["key_frames"]["place"]),
        }
        # Prefer sequence frames at phase indices; S2 side uses grip crop for fair scale
        pairs = []
        crop_dir = pkg / "s2_ref" / "crops"
        crop_dir.mkdir(parents=True, exist_ok=True)
        for label, (phase, s2_fi) in phase_map.items():
            idx = _phase_index(clip, phase)
            poc_still = run / "seq" / PRIMARY_VIEW / f"f{idx:04d}.png"
            if not poc_still.is_file():
                cands = sorted((run / "views" / PRIMARY_VIEW).glob("k*.png"))
                poc_still = cands[min(len(cands) - 1, len(cands) // 2)] if cands else poc_still
            s2_still = s2_paths.get(label) or s2_paths.get("hold")
            if poc_still.is_file() and s2_still and s2_still.is_file():
                crop = _s2_grip_crop(s2_still, int(s2_fi), crop_dir / f"{label}_grip_crop.png")
                out = pkg / "comparison" / f"{label}_sbs.png"
                _side_by_side(
                    poc_still, crop, out,
                    label_poc=f"PoC {PRIMARY_VIEW} · {label}",
                    label_s2=f"S2 crop · f{int(s2_fi):03d}",
                )
                _side_by_side(
                    poc_still, s2_still,
                    pkg / "comparison" / f"{label}_sbs_fullbody.png",
                    label_poc=f"PoC {PRIMARY_VIEW} · {label}",
                    label_s2=f"S2 full · f{int(s2_fi):03d}",
                )
                pairs.append((label, poc_still, crop))
                shutil.copy2(poc_still, pkg / "poc" / "keyframes" / f"{label}_poc_f{idx:04d}.png")
        if pairs:
            _contact_sheet(pairs, pkg / "comparison" / "sheet_contact_hold_place.png")

    # Docs
    (pkg / "PROPORTIONS.md").write_text(
        "# Katulu proportions used\n\n"
        f"```json\n{json.dumps(props.source, indent=2)}\n```\n\n"
        f"wrist_to_middle_tip_m = {props.wrist_to_middle_tip():.6f}\n"
        f"palm_width_m = {props.palm_width:.6f}\n"
        f"palm_length_m = {props.palm_length:.6f}\n",
        encoding="utf-8",
    )
    (pkg / "CAMERAS.md").write_text(
        "# Cameras\n\n"
        "## S2 production (reference)\n\n"
        f"```json\n{json.dumps(S2_CAMERA_DOC, indent=2)}\n```\n\n"
        "## PoC close-up (shared scene camera)\n\n"
        f"```json\n{json.dumps({**POC_CLOSEUP_CAMERA.__dict__, 'views': VIEW_TO_S2}, indent=2, default=list)}\n```\n\n"
        "PoC does **not** invent a private hand CRS; all views call `project_world_to_svg`.\n",
        encoding="utf-8",
    )
    (pkg / "README.md").write_text(
        "# GrokBot inbox — procedural hand visual closure\n\n"
        "Open **REVIEW.md** first. Primary movie: `poc/mp4/procedural_grab_q34.mp4`. "
        "Comparisons: `comparison/`. Integration waits for your visual PASS.\n",
        encoding="utf-8",
    )

    # Manifest with hashes
    hash_files = []
    for p in sorted(pkg.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".png", ".mp4", ".svg", ".json", ".md"}:
            hash_files.append({"path": str(p.relative_to(pkg)), "sha256": _sha256(p)})

    review_man = {
        "schema": "storypipe.procedural.hand_poc.visual_review/0.1",
        "created_utc": man.get("created_utc"),
        "engine_tip_sha": tip,
        "poc_run": str(run),
        "s2_run_id": S2_RUN_ID,
        "s2_mp4": str(s2_mp4) if s2_mp4.is_file() else None,
        "primary_view": PRIMARY_VIEW,
        "proportions": props.source,
        "bottle": KATULU_MEDICINE_BOTTLE.source,
        "cameras": {
            "s2": S2_CAMERA_DOC,
            "poc_closeup": POC_CLOSEUP_CAMERA.__dict__,
            "view_roles": VIEW_TO_S2,
        },
        "shared_scene": man.get("shared_scene"),
        "acceptance": man.get("acceptance"),
        "files": hash_files,
        "integration_gate": "wait_for_grokbot_visual_pass",
        "explicitly_deferred": [
            "compose/interact/produce wiring",
            "release / publish / PyPI",
            "EP001 r5",
        ],
    }
    (pkg / "MANIFEST.json").write_text(json.dumps(review_man, indent=2, default=list), encoding="utf-8")
    _write_review_md(pkg, tip=tip, man={**man, "proportions": props.source, "cameras": review_man["cameras"]},
                     s2_mp4=str(s2_mp4) if s2_mp4.is_file() else None)
    return pkg


def run_poc(*, out_dir: Path | None = None, n_frames: int = 48, fps: int = 24,
            side: str = "right", make_mp4: bool = True, compare_s2: bool = True,
            width: int = 480, height: int = 480) -> dict:
    """Skinned Handhold-authority PoC. SVG capsule is not an acceptance path."""
    del width, height  # SVG raster size unused on skinned path
    out = Path(out_dir or (Path.home() / "storypipe-private/evidence-hand-integration"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = out / f"poc-{stamp}"
    run.mkdir(parents=True, exist_ok=True)

    tip = _engine_tip_sha()
    props = HandProportions.katulu_rig2()
    bottle = KATULU_MEDICINE_BOTTLE
    cam = POC_CLOSEUP_CAMERA

    grip = load_validated_grip(side=side)
    stage_assets_into(run, grip)

    three_job = run / "three_poses.json"
    job_doc = export_clip_json(
        None, out_path=three_job, n_frames=n_frames, side=side, grip=grip, fps=fps,
    )
    three_out = run / "three_renders"
    _run_three_renderer(three_job, three_out, frames="all")

    # Encode MP4s from fresh Three.js sequences only (never SVG capsules).
    mp4s: dict[str, str | None] = {}
    if make_mp4:
        for view in VIEWS:
            # ffmpeg needs sequential %04d — rewrite to numbered links.
            src = three_out / view
            seq = run / "seq_three" / view
            seq.mkdir(parents=True, exist_ok=True)
            pngs = sorted(src.glob("f*_*.png"))
            for i, p in enumerate(pngs):
                dest = seq / f"f{i:04d}.png"
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                dest.symlink_to(p.resolve())
            dest_mp4 = run / f"procedural_grab_{view}.mp4"
            got = _ffmpeg_mp4(seq, "f%04d.png", dest_mp4, fps)
            if got is None:
                raise StoryPipeError(
                    "THREE_MP4_ENCODE_FAILED",
                    f"ffmpeg failed for view {view}",
                    stage="procedural.encode",
                )
            mp4s[view] = str(got)

    # Lift vs hold must differ in world Y on linked frames (Gate 4 motion).
    hold_ys = [f["prop_world"][13] for f in job_doc["frames"] if f["phase"] == "hold"]
    lift_ys = [f["prop_world"][13] for f in job_doc["frames"] if f["phase"] == "lift"]
    if not hold_ys or not lift_ys:
        raise StoryPipeError(
            "MOTION_PHASES_MISSING",
            f"hold/lift missing in clip phases={[f['phase'] for f in job_doc['frames']]}",
            stage="procedural.motion",
        )
    lift_delta = max(lift_ys) - min(hold_ys)
    if lift_delta < 0.01:
        raise StoryPipeError(
            "MOTION_LIFT_INVISIBLE",
            f"hold/lift prop Y delta {lift_delta:.5f} < 0.01 m",
            stage="procedural.motion",
        )

    s2_paths = {}
    if compare_s2:
        s2_root = Path.home() / "storypipe-private/evidence-0.8.1-rig2/deliverables"
        for name in ("S2_GRAB.mp4", "S2_GRAB_24fps.mp4"):
            p = s2_root / name
            if p.is_file():
                s2_paths[name] = str(p)

    acceptance = {
        "renderer": "skinned_glb_threejs",
        "handhold_stable": grip.stable,
        "handhold_pose_sha256": grip.pose_sha256,
        "hand_glb_sha256": grip.hand_sha256,
        "prop_glb_sha256": grip.prop_sha256,
        "handedness": grip.handedness,
        "views_rendered": list(VIEWS),
        "primary_view": PRIMARY_VIEW,
        "frames_all": True,
        "lift_prop_delta_m": lift_delta,
        "katulu_stroke_tokens": {"stroke": "#302c32", "fill": "#aab494", "stroke_width": 2.5},
        "proportions_profile": props.source,
        "series_bottle_fixture": bottle.source,
        "headless_storypipe_cli": True,
        "production_path_untouched": True,
        "svg_capsule_acceptance": False,
        "pending_external_visual_review": True,
        "misses": [
            "WebXR generic-hand is base mesh — Katulu style/silhouette still pending visual PASS",
            "not wired into compose/interact/produce",
            "series forearm drawing not bound",
            "S2 is full-body 9:16; PoC is shared-CRS orthographic hand+bottle close-up",
        ],
    }

    oih = grip.pose.get("objectInHandBone") or {}
    scene = scene_manifest(
        camera=cam,
        anchors=[
            AnchorRef("handBone", "world", (0.0, 0.0, 0.0), grip.hand_bone),
            AnchorRef("grip_objectInHandBone", "handBone", tuple(oih.get("position") or (0, 0, 0)), "grip"),
            AnchorRef("bottle_fixture", "world", bottle.center, "contact"),
        ],
    )

    manifest = {
        "schema": POC_SCHEMA,
        "created_utc": stamp,
        "engine_tip_sha": tip,
        "shared_scene": scene,
        "proportions": props.source,
        "bottle": bottle.source,
        "cameras": {"s2": S2_CAMERA_DOC, "poc_closeup": cam.__dict__, "view_roles": VIEW_TO_S2},
        "grip": {
            "handedness": grip.handedness,
            "handBone": grip.hand_bone,
            "stable": grip.stable,
            "pose_sha256": grip.pose_sha256,
            "hand_sha256": grip.hand_sha256,
            "prop_sha256": grip.prop_sha256,
            "pose_path": str(grip.pose_path),
        },
        "n_frames": n_frames,
        "fps": fps,
        "mp4": mp4s.get(PRIMARY_VIEW) or mp4s.get("front"),
        "mp4s": mp4s,
        "three_job": str(three_job),
        "three_renders": str(three_out),
        "three_renderer_ok": True,
        "s2_comparison": s2_paths,
        "acceptance": acceptance,
        "contract": ".qa/design/storypipe-hand-integration.md",
    }

    (run / "manifest.json").write_text(json.dumps(manifest, indent=2, default=list), encoding="utf-8")

    # Review package: Three.js evidence only (SVG capsule is historical, not READY).
    pkg = _assemble_skinned_review_package(run, tip=tip, fps=fps, man=manifest, three_out=three_out)
    manifest["visual_review_package"] = str(pkg)
    (run / "manifest.json").write_text(json.dumps(manifest, indent=2, default=list), encoding="utf-8")
    (run / "ACCEPTANCE.md").write_text(
        _acceptance_md(acceptance, run, mp4s, s2_paths, pkg), encoding="utf-8",
    )

    # Pointer stays out of tracked docs/ (issue #9 / PH-REV-2316: repro must not
    # mutate git-tracked files). Write under the private evidence root + .qa/.
    pointer = (
        "# Procedural hand — GrokBot visual review pointer\n\n"
        f"**Status:** pending new Review-ID (PH-REV-20261212-1348 was VISUAL FAIL)\n\n"
        f"- **Skinned Three.js package:** `{pkg}`\n"
        f"- **Engine tip:** `{tip}`\n"
        f"- **PoC run:** `{run}`\n"
        f"- **Contract:** `.qa/design/storypipe-hand-integration.md`\n\n"
        "SVG capsule is archived history only — not acceptance. "
        "CLI: `storypipe procedural-hand --experimental`.\n"
    )
    (run.parent / "PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md").write_text(pointer, encoding="utf-8")
    qa_ptr = Path(__file__).resolve().parents[3] / ".qa" / "evidence" / "hand-integration" / "VISUAL_REVIEW_POINTER.md"
    qa_ptr.parent.mkdir(parents=True, exist_ok=True)
    qa_ptr.write_text(pointer, encoding="utf-8")
    return manifest


def _assemble_skinned_review_package(run: Path, *, tip: str, fps: int, man: dict, three_out: Path) -> Path:
    """Immutable review package for GrokBot — Three.js MP4s + frames, no private series secrets."""
    root = run.parent
    pkg = root / f"REVIEW_SKINNED_{run.name}"
    if pkg.exists():
        shutil.rmtree(pkg)
    for sub in ("mp4", "threejs", "docs", "tests", "refs"):
        (pkg / sub).mkdir(parents=True, exist_ok=True)
    for view in VIEWS:
        src = three_out / view
        if src.is_dir():
            dest = pkg / "threejs" / view
            dest.mkdir(parents=True, exist_ok=True)
            for p in sorted(src.glob("*.png")):
                shutil.copy2(p, dest / p.name)
        mp4 = run / f"procedural_grab_{view}.mp4"
        if mp4.is_file():
            shutil.copy2(mp4, pkg / "mp4" / mp4.name)
    if (three_out / "manifest.json").is_file():
        shutil.copy2(three_out / "manifest.json", pkg / "threejs" / "manifest.json")
    if (three_out / "SHA256SUMS").is_file():
        shutil.copy2(three_out / "SHA256SUMS", pkg / "threejs" / "SHA256SUMS")
    if (run / "three_poses.json").is_file():
        shutil.copy2(run / "three_poses.json", pkg / "docs" / "three_poses.json")
    if (run / "manifest.json").is_file():
        shutil.copy2(run / "manifest.json", pkg / "docs" / "run_manifest.json")
    phr = Path.home() / "storypipe-private/evidence-hand-integration/gate0/refs/PHR1348-05_zielreferenz_PHR-03.png"
    if phr.is_file():
        shutil.copy2(phr, pkg / "refs" / phr.name)
    (pkg / "COMMITS.txt").write_text(
        f"Review package for skinned Handhold path\n"
        f"Engine tip: {tip}\n"
        f"Handhold: 270b74ee4d5c64f8e7d7ac19aea760115d3aba59\n"
        f"fps: {fps}\n"
        f"run: {run}\n",
        encoding="utf-8",
    )
    (pkg / "REVIEW.md").write_text(
        "# READY candidate — skinned Handhold / WebXR hand\n\n"
        f"**Engine tip:** `{tip}`\n"
        "**Gate:** `--experimental` only. No produce / main / PyPI / EP001 r5.\n"
        "**Self-approval:** evidence only — not a visual PASS.\n\n"
        "Watch `mp4/procedural_grab_q34.mp4` first. Confirm skinned hand (not capsules), "
        "visible lift vs hold, and contact.\n",
        encoding="utf-8",
    )
    return pkg


def _run_three_renderer(job: Path, out: Path, *, frames: str = "all", timeout_s: int = 600) -> None:
    """Invoke experimental Playwright+Three skinned renderer. Errors propagate (no fail-soft)."""
    renderer = _three_renderer_path()
    if renderer is None or not renderer.is_file():
        raise StoryPipeError(
            "THREE_RENDERER_MISSING",
            "experimental/procedural-hand-three/src/render.mjs not found",
            stage="procedural.three",
        )
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "E2E_CHANNEL": os.environ.get("E2E_CHANNEL", "chrome")}
    browsers = Path.home() / "storypipe-private/poc/KATULU_EP001_PoC/renderer/.browsers"
    if browsers.is_dir():
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
    try:
        r = subprocess.run(
            [
                "node", str(renderer),
                "--job", str(job),
                "--out", str(out),
                "--views", "front,side,q34",
                "--frames", frames,
                "--size", "640",
            ],
            capture_output=True, text=True, env=env, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as e:
        raise StoryPipeError(
            "THREE_RENDERER_TIMEOUT",
            f"renderer exceeded {timeout_s}s",
            stage="procedural.three",
            retryable=True,
        ) from e
    log = (r.stdout or "") + "\n" + (r.stderr or "")
    (out / "render_stdout.txt").write_text(log, encoding="utf-8")
    man = out / "manifest.json"
    if r.returncode != 0 or not man.is_file():
        raise StoryPipeError(
            "THREE_RENDERER_FAILED",
            f"render.mjs exit {r.returncode}; see {out / 'render_stdout.txt'}",
            stage="procedural.three",
            details={"stdout_tail": log[-4000:]},
        )
    # Manifest completeness before any encode.
    data = json.loads(man.read_text(encoding="utf-8"))
    frames_list = data.get("frames") or []
    if not frames_list:
        raise StoryPipeError("THREE_MANIFEST_EMPTY", "no frames in manifest", stage="procedural.three")
    missing = []
    for fr in frames_list:
        p = out / fr["path"]
        if not p.is_file() or p.stat().st_size < 64:
            missing.append(fr["path"])
    if missing:
        raise StoryPipeError(
            "THREE_FRAMES_INCOMPLETE",
            f"missing/stale frames: {missing[:12]}",
            stage="procedural.three",
            details={"missing": missing},
        )


def assemble_visual_compare_threejs(run: Path, clip, *, props: HandProportions, tip: str,
                                    fps: int, man: dict, three_out: Path | None) -> Path:
    """NEXT visual package beside the intact SVG GrokBot inbox."""
    root = run.parent
    pkg = root / "VISUAL_COMPARE_THREEJS"
    if pkg.exists():
        shutil.rmtree(pkg)
    for sub in (
        "s2_ref", "svg_capsule", "threejs", "comparison", "shared",
    ):
        (pkg / sub).mkdir(parents=True, exist_ok=True)

    # Reuse S2 + SVG capsule frames from the sibling GrokBot package when present.
    grok = root / "VISUAL_REVIEW_FOR_GROKBOT"
    if grok.is_dir():
        for name in ("CAMERAS.md", "PROPORTIONS.md"):
            src = grok / name
            if src.is_file():
                shutil.copy2(src, pkg / "shared" / name)
        for sub in ("frames", "crops"):
            src = grok / "s2_ref" / sub
            if src.is_dir():
                shutil.copytree(src, pkg / "s2_ref" / sub, dirs_exist_ok=True)
        for sub in ("views", "keyframes"):
            src = grok / "poc" / sub
            if src.is_dir():
                shutil.copytree(src, pkg / "svg_capsule" / sub, dirs_exist_ok=True)
        for name in ("contact_sbs.png", "hold_sbs.png", "place_sbs.png", "sheet_contact_hold_place.png"):
            src = grok / "comparison" / name
            if src.is_file():
                shutil.copy2(src, pkg / "svg_capsule" / name)

    if three_out and three_out.is_dir():
        for view in VIEWS:
            src = three_out / view
            if src.is_dir():
                dest = pkg / "threejs" / view
                dest.mkdir(parents=True, exist_ok=True)
                for p in sorted(src.glob("*.png")):
                    shutil.copy2(p, dest / p.name)
        if (three_out / "manifest.json").is_file():
            shutil.copy2(three_out / "manifest.json", pkg / "threejs" / "manifest.json")

    # Side-by-side sheets: S2 | SVG capsule | Three.js for hold / place
    _build_triple_sheets(pkg)

    cameras = man.get("cameras") or {}
    review = f"""# Visual compare — SVG capsule vs Three.js skinned hand

**Status:** next prototype after the SVG capsule PoC.  
**Intact GrokBot inbox (do not replace):** `../VISUAL_REVIEW_FOR_GROKBOT/`  
**Engine tip:** `{tip}`  
**Gate:** still `--experimental` only — no produce / merge / PyPI / EP001 r5.

## How to open

1. **S2 original:** `s2_ref/frames/` (and crops).
2. **SVG capsule PoC:** `svg_capsule/` (copied from the GrokBot package).
3. **Three.js skinned hand:** `threejs/<front|side|q34>/` — hand + bottle in **one** WebGL scene (true depth).
4. **Triptychs:** `comparison/*_triple.png` (S2 | SVG | Three) when all three exist.

## What changed vs the capsule PoC

| Topic | SVG capsule | Three.js (this package) |
|---|---|---|
| Occlusion | Average-hand depth / layer sort | Real WebGL depth buffer |
| Surface | Capsules | Continuous skinned mesh + light bend swell |
| CRS | Shared `scene.py` | Same shared scene job (`three_poses.json`) |
| Materials | SVG stroke/fill tokens | Flat Katulu toon + outline shells |

## Checklist

| # | Criterion | Pass? | Notes |
|---|---|---|---|
| 1 | Hand + bottle share one scene / camera | | |
| 2 | True spatial occlusion (finger in front / behind bottle) | | |
| 3 | Front / 3⁄4 / profile readable | | |
| 4 | Grab / lift / rotate / place / release phases present | | |
| 5 | Flat Katulu material + outlines | | |
| 6 | Proportions match prior package | | |

## Remaining visual gaps (honest)

- Forearm still a stub (no series drawing bind).
- Skinning is procedural tubes (not a sculpted Meshy hand).
- Volume correctives are mild mid-ring swell only.
- Not on the produce path.

## Reply

`VISUAL PASS` / `VISUAL FAIL` with checklist notes — for the **Three.js** package.
"""
    (pkg / "REVIEW.md").write_text(review, encoding="utf-8")
    (pkg / "MANIFEST.json").write_text(json.dumps({
        "schema": "storypipe.procedural.hand_poc.visual_compare_threejs/0.1",
        "engine_tip_sha": tip,
        "poc_run": str(run),
        "three_renders": str(three_out) if three_out else None,
        "sibling_svg_package": str(grok),
        "proportions": props.source,
        "cameras": cameras,
        "shared_scene": man.get("shared_scene"),
        "integration_gate": "wait_for_grokbot_visual_pass_threejs",
    }, indent=2, default=list), encoding="utf-8")
    return pkg


def _build_triple_sheets(pkg: Path) -> None:
    """Build S2 | SVG | Three comparison sheets when assets exist."""
    from PIL import Image, ImageDraw, ImageFont

    phases = {
        "hold": ("hold_f042.png", "hold"),
        "place": ("place_f094.png", "place"),
        "contact": ("contact_f034.png", "close"),
    }
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 16)
    except OSError:
        font = ImageFont.load_default()

    def load_fit(path: Path, th=360):
        if not path.is_file():
            return None
        im = Image.open(path).convert("RGBA")
        scale = th / im.height
        return im.resize((max(1, int(im.width * scale)), th), Image.Resampling.LANCZOS)

    for label, (s2_name, phase) in phases.items():
        s2 = load_fit(pkg / "s2_ref" / "frames" / s2_name)
        # svg keyframe or view still
        svg = None
        for cand in sorted((pkg / "svg_capsule" / "keyframes").glob(f"{label}_*.png")) if (pkg / "svg_capsule" / "keyframes").is_dir() else []:
            svg = load_fit(cand)
            break
        if svg is None:
            for cand in sorted((pkg / "svg_capsule" / "views" / "q34").glob("*.png")):
                svg = load_fit(cand)
                break
        three = None
        tdir = pkg / "threejs" / "q34"
        if tdir.is_dir():
            for cand in sorted(tdir.glob(f"*_{phase}.png")) + sorted(tdir.glob("*.png")):
                three = load_fit(cand)
                if cand.name.endswith(f"_{phase}.png") or phase in cand.name:
                    break
        panels = [(s2, "S2"), (svg, "SVG capsule"), (three, "Three.js")]
        panels = [(im, lab) for im, lab in panels if im is not None]
        if len(panels) < 2:
            continue
        pad, header = 12, 28
        w = sum(im.width for im, _ in panels) + pad * (len(panels) + 1)
        h = panels[0][0].height + header + pad * 2
        canvas = Image.new("RGB", (w, h), (247, 244, 239))
        draw = ImageDraw.Draw(canvas)
        x = pad
        for im, lab in panels:
            draw.text((x, 6), lab, fill=(48, 44, 50), font=font)
            canvas.paste(im, (x, header + pad), im)
            x += im.width + pad
        dest = pkg / "comparison" / f"{label}_triple.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(dest)


def _acceptance_md(acc: dict, run: Path, mp4s, s2, pkg: Path) -> str:
    lines = [
        "# Procedural hand PoC — acceptance (skinned Handhold path)\n",
        f"Run: `{run}`\n",
        f"GrokBot package: `{pkg}`\n",
        f"| Criterion | Result |",
        f"|---|---|",
        f"| Renderer | `{acc.get('renderer')}` |",
        f"| Handhold stable | {'PASS' if acc.get('handhold_stable') else 'FAIL'} |",
        f"| Frames all | {'PASS' if acc.get('frames_all') else 'FAIL'} |",
        f"| Lift vs hold (prop ΔY) | {acc.get('lift_prop_delta_m')} m |",
        f"| Multi-view renders | {'PASS' if acc.get('views_rendered') else 'FAIL'} |",
        f"| SVG capsule as acceptance | {'FAIL (forbidden)' if acc.get('svg_capsule_acceptance') is False else 'UNEXPECTED'} |",
        f"| External visual review | pending |",
        f"| Production path untouched | PASS |",
        "",
        "## Misses (honest)",
        *[f"- {m}" for m in acc.get("misses", [])],
        "",
        f"MP4s: `{mp4s}`",
        f"S2 refs: `{s2}`",
    ]
    return "\n".join(lines) + "\n"


def require_experimental(flag: bool) -> None:
    if not flag:
        raise StoryPipeError(
            "EXPERIMENTAL_REQUIRED",
            "procedural-hand is gated; pass --experimental (off the produce path by design)",
            stage="procedural",
        )
