"""Visual review markdown writer and assembled review package."""
from __future__ import annotations

from ..hand import HandProportions
from ..object import KATULU_MEDICINE_BOTTLE
from ..scene import POC_CLOSEUP_CAMERA, S2_CAMERA_DOC, S2_RUN_ID, VIEW_TO_S2
from .media import PRIMARY_VIEW, VIEWS, _phase_index, _sha256

import json
import shutil
from pathlib import Path

from .media import _contact_sheet, _extract_s2_frames, _s2_grip_crop, _side_by_side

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
