"""Core GateResult, paths, baseline loader, git helpers, and pin verification."""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...errors import StoryPipeError
from ...util import sha_file

REPO = Path(__file__).resolve().parents[4]
BASELINE_PATH = REPO / ".qa/acceptance/hand-integration-baseline.json"
EVIDENCE_ROOT = REPO / ".qa/evidence/hand-integration"
PRIVATE_EVIDENCE = Path.home() / "storypipe-private/evidence-hand-integration"
_PRIVATE_EVIDENCE_DEFAULT = PRIVATE_EVIDENCE
_PUBLIC_EVIDENCE_DEFAULT = EVIDENCE_ROOT


def _private_evidence_root() -> Path:
    env_home = os.environ.get("HOME")
    home = Path(env_home) if env_home else Path.home()
    return home / "storypipe-private/evidence-hand-integration"


def default_grip_first_bundle() -> Path:
    env_bundle = os.environ.get("STORYPIPE_GRIP_BUNDLE")
    if env_bundle:
        return Path(env_bundle).expanduser()
    return _private_evidence_root() / "g02v2_gripfirst/g02cd_work"

GATE_IDS = ("g00", "g01", "g02", "g03", "g04", "g05", "g06", "g07")
TECHNICAL_READY = ("g00", "g01", "g02", "g03", "g04", "g05")

VALID_STATUSES = frozenset({"PASS", "FAIL", "BLOCKED", "NOT_IMPLEMENTED", "WAITING_HUMAN", "SKIP", "BUILT"})
# Builder inventory only — not a gate verdict; check_g05 must still evaluate.
INVENTORY_STATUSES = frozenset({"BUILT"})
# SKIP of a required check is never READY.
BLOCKING = frozenset({"FAIL", "BLOCKED", "NOT_IMPLEMENTED", "WAITING_HUMAN", "SKIP"})



_sha256 = sha_file


def load_baseline(path: Path | None = None) -> dict:
    p = Path(path) if path else BASELINE_PATH
    if not p.is_file():
        raise StoryPipeError("GATE_BASELINE_MISSING", f"baseline not found: {p}", stage="g00")
    return json.loads(p.read_text(encoding="utf-8"))


def git_head(repo: Path | None = None) -> str:
    root = Path(repo) if repo else REPO
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        raise StoryPipeError("GATE_GIT_HEAD", f"cannot read git HEAD: {e}", stage="g00") from e
    return out


def git_dirty(repo: Path | None = None) -> bool:
    root = Path(repo) if repo else REPO
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "status", "--porcelain"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return True
    return bool(out.strip())


@dataclass
class GateResult:
    gate: str
    status: str
    reasons: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    exit_code: int = 0

    def to_dict(self) -> dict:
        return {
            "gate": self.gate,
            "status": self.status,
            "reasons": list(self.reasons),
            "evidence": dict(self.evidence),
            "exit_code": int(self.exit_code),
        }


def _fail(gate: str, *reasons: str, evidence: dict | None = None, code: int = 1) -> GateResult:
    return GateResult(gate=gate, status="FAIL", reasons=list(reasons), evidence=evidence or {}, exit_code=code)


def _pass(gate: str, *, evidence: dict | None = None, reasons: list[str] | None = None) -> GateResult:
    return GateResult(gate=gate, status="PASS", reasons=list(reasons or []), evidence=evidence or {}, exit_code=0)


def _blocked(gate: str, *reasons: str, evidence: dict | None = None) -> GateResult:
    return GateResult(
        gate=gate, status="BLOCKED", reasons=list(reasons), evidence=evidence or {}, exit_code=2
    )


def _not_impl(gate: str, *reasons: str) -> GateResult:
    return GateResult(
        gate=gate, status="NOT_IMPLEMENTED", reasons=list(reasons), evidence={}, exit_code=3
    )


def verify_asset_pins(baseline: dict, *, repo: Path | None = None) -> list[str]:
    """Return error strings for missing or hash-mismatched pinned assets."""
    root = Path(repo) if repo else REPO
    errs: list[str] = []
    assets = baseline.get("assets") or {}
    if not assets:
        errs.append("baseline.assets empty")
        return errs
    for name, meta in assets.items():
        rel = meta.get("path")
        expect = meta.get("sha256")
        if not rel or not expect:
            errs.append(f"{name}: missing path/sha256 in baseline")
            continue
        path = root / rel
        if not path.is_file():
            errs.append(f"{name}: file missing at {rel}")
            continue
        got = _sha256(path)
        if got != expect:
            errs.append(f"{name}: sha256 mismatch got={got} expected={expect}")
    return errs


def verify_private_phr03(baseline: dict) -> list[str]:
    refs = (baseline.get("private_refs") or {}).get("phr03") or {}
    path_s = refs.get("path") or ""
    expect = refs.get("sha256")
    path = Path(path_s).expanduser()
    if not path_s:
        return ["phr03 path missing in baseline"]
    if not path.is_file():
        return [f"phr03 missing (private): {path}"]
    if expect and _sha256(path) != expect:
        return [f"phr03 sha256 mismatch at {path}"]
    return []


def detect_pose_position_drop(*, side: str = "right") -> dict[str, Any]:
    """Reproduce RED-POSE-POSITION-DROP on current blend_bones output.

    Handhold free bones carry local ``position``; StoryPipe blend must preserve it.
    """
    from ..handhold_grip import blend_bones, load_validated_grip

    grip = load_validated_grip(side=side)
    pose_bones = {b["name"]: b for b in (grip.pose.get("bones") or []) if "name" in b}
    blended = blend_bones(grip.pose, t_hold=1.0)
    missing_pos: list[str] = []
    dropped: list[dict] = []
    for b in blended:
        name = b.get("name")
        src = pose_bones.get(name) or {}
        if "position" not in src:
            continue
        if "position" not in b:
            missing_pos.append(str(name))
            dropped.append({
                "name": name,
                "source_position": src["position"],
                "blended_keys": sorted(b.keys()),
            })
    return {
        "side": side,
        "source_bones_with_position": sum(1 for b in pose_bones.values() if "position" in b),
        "blended_bones": len(blended),
        "missing_position_count": len(missing_pos),
        "missing_position_bones": missing_pos,
        "samples": dropped[:5],
        "defect": len(missing_pos) > 0,
    }


def detect_prop_mesh_mismatch() -> dict[str, Any]:
    """Detect RED-PROP-MESH-MISMATCH: job prop dims vs calibrated GLB + renderer load path."""
    baseline = load_baseline()
    bottle = baseline["assets"]["medicine_bottle_calibrated.glb"]
    glb_h = float(bottle["height_m"])
    from ..three_export import export_clip_json
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = export_clip_json(None, out_path=Path(td) / "job.json", n_frames=4)
    prop = doc.get("prop") or {}
    export_h = float(prop.get("height") or 0.0)
    app_js = (REPO / "experimental/procedural-hand-three/src/app.js").read_text(encoding="utf-8")
    # Acceptance path must load the pinned GLB (not silent parametric default).
    loads_prop_glb = "job.assets?.prop_glb_url" in app_js or "job.assets.prop_glb_url" in app_js
    requires_glb = "prop_glb_url required" in app_js
    allow_parametric = bool(prop.get("allow_parametric"))
    height_mismatch = abs(export_h - glb_h) > 0.005
    defect = height_mismatch or (not loads_prop_glb) or (not requires_glb) or allow_parametric
    return {
        "glb_height_m": glb_h,
        "export_prop_height_m": export_h,
        "height_delta_m": abs(export_h - glb_h),
        "app_uses_buildBottleFromSpec": "buildBottleFromSpec" in app_js,
        "app_loads_prop_glb_mesh": loads_prop_glb and requires_glb,
        "allow_parametric": allow_parametric,
        "defect": defect,
    }
