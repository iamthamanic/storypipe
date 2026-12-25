"""Skinned fingertip ↔ prop contact measurement bridge (G02 / issue #6).

Runs the experimental Three.js ``measure-contact.mjs`` against a Handhold job so
QA uses the same deformed mesh the renderer draws — not joint proxies alone.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from ..errors import StoryPipeError
from .three_export import export_clip_json, export_grip_first_clip_json

REPO = Path(__file__).resolve().parents[3]
MEASURE_JS = REPO / "experimental/procedural-hand-three/src/measure-contact.mjs"
PKG = REPO / "experimental/procedural-hand-three"


def run_contact_measure(
    *,
    side: str = "right",
    out_path: Path | None = None,
    mutate_offset_mm: float = 0.0,
    n_frames: int = 36,
    timeout_s: float = 120.0,
    bundle_dir: Path | None = None,
    prop_asset: str = "medicine_bottle_cup_retarget",
) -> dict:
    """Export a job and measure hold-frame skinned contact. Returns contact JSON."""
    if not MEASURE_JS.is_file():
        raise StoryPipeError("CONTACT_MEASURE_MISSING", f"missing {MEASURE_JS}", stage="g02")
    with tempfile.TemporaryDirectory(prefix="sp-contact-") as td:
        td_path = Path(td)
        job_path = td_path / "job.json"
        if bundle_dir is not None:
            doc = export_grip_first_clip_json(
                Path(bundle_dir),
                out_path=job_path,
                side=side,
                prop_asset=prop_asset,
                n_frames=n_frames,
                fps=24,
            )
            hold_idx = next((f["i"] for f in doc["frames"] if f.get("linked") and f.get("phase") == "hold"), 12)
        else:
            export_clip_json(None, out_path=job_path, n_frames=n_frames, side=side, fps=24)
            hold_idx = None
        out = Path(out_path) if out_path else td_path / "contact.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "node",
            str(MEASURE_JS),
            "--job",
            str(job_path),
            "--out",
            str(out),
        ]
        if hold_idx is not None:
            cmd.extend(["--frame", str(hold_idx)])
        if bundle_dir is not None:
            cmd.extend(["--extra-assets", str(Path(bundle_dir) / "props")])
        if mutate_offset_mm:
            cmd.extend(["--mutate-offset-mm", str(mutate_offset_mm)])
        env = os.environ.copy()
        # Prefer Chrome on macOS when present; Linux must not assume chrome channel.
        if "E2E_CHANNEL" not in env and "PLAYWRIGHT_CHANNEL" not in env:
            if (Path("/Applications/Google Chrome.app")).exists():
                env["E2E_CHANNEL"] = "chrome"
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(PKG),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise StoryPipeError(
                "CONTACT_MEASURE_TIMEOUT",
                f"measure-contact timed out after {timeout_s}s",
                stage="g02",
                details=[str(e)],
            ) from e
        if not out.is_file():
            raise StoryPipeError(
                "CONTACT_MEASURE_FAIL",
                f"no contact JSON (exit={proc.returncode})",
                stage="g02",
                details=[proc.stdout[-2000:], proc.stderr[-2000:]],
            )
        doc = json.loads(out.read_text(encoding="utf-8"))
        doc["_measure_exit"] = proc.returncode
        doc["_measure_stdout"] = proc.stdout[-4000:]
        doc["_measure_stderr"] = proc.stderr[-4000:]
        return doc


def evaluate_contact(doc: dict, *, expect_ok: bool = True) -> list[str]:
    """Return error strings if contact doc violates G02 rules."""
    errs: list[str] = []
    if doc.get("schema") != "storypipe.hand.contact/1.0":
        errs.append(f"bad schema {doc.get('schema')!r}")
    tol = float(doc.get("tolerance_mm") or 2.0)
    if tol > 2.0 + 1e-9:
        errs.append(f"tolerance loosened beyond baseline 2mm: {tol}")
    if expect_ok:
        if not doc.get("ok"):
            errs.append("contact.ok is false")
        if doc.get("full_hand_ok") is False:
            errs.append(
                f"full_hand_ok is false (max={doc.get('full_hand_max_penetration_mm')}mm, "
                f"bone={doc.get('full_hand_worst_bone')})"
            )
        if doc.get("full_hand_max_penetration_mm") is not None and float(doc["full_hand_max_penetration_mm"]) > tol:
            errs.append(
                f"full-hand penetration {doc.get('full_hand_max_penetration_mm')}mm > {tol}mm "
                f"({doc.get('full_hand_worst_bone')})"
            )
        if not doc.get("thumb_opposition_contact"):
            errs.append("thumb opposition contact missing")
        if int(doc.get("independent_finger_contacts") or 0) < 2:
            errs.append("need >=2 non-thumb finger contacts")
        for f in doc.get("fingers") or []:
            if f.get("penetration"):
                errs.append(f"penetration on {f.get('bone')}")
    else:
        if doc.get("ok"):
            errs.append("expected contact failure for negative mutation, got ok=true")
    return errs
