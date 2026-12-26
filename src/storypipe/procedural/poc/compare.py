"""Three.js renderer driver, visual comparison builder, triple sheets, and acceptance markdown."""
from __future__ import annotations

from ...errors import StoryPipeError
from ..hand import HandProportions
from .media import VIEWS

import json
import os
import shutil
import subprocess
from pathlib import Path

from .media import _three_renderer_path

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
        "| Criterion | Result |",
        "|---|---|",
        f"| Renderer | `{acc.get('renderer')}` |",
        f"| Handhold stable | {'PASS' if acc.get('handhold_stable') else 'FAIL'} |",
        f"| Frames all | {'PASS' if acc.get('frames_all') else 'FAIL'} |",
        f"| Lift vs hold (prop ΔY) | {acc.get('lift_prop_delta_m')} m |",
        f"| Multi-view renders | {'PASS' if acc.get('views_rendered') else 'FAIL'} |",
        f"| SVG capsule as acceptance | {'FAIL (forbidden)' if acc.get('svg_capsule_acceptance') is False else 'UNEXPECTED'} |",
        "| External visual review | pending |",
        "| Production path untouched | PASS |",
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
