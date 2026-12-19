"""Fail-closed hand-integration acceptance gates (PH-G00 … PH-G07).

Evaluates raw evidence artefacts and exit codes. Never invents PASS from test
counts or a bare status flag. Missing later checks are BLOCKED, not dummy PASS.
External visual PASS (GrokBot / human) stays separate from technical READY.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import StoryPipeError

REPO = Path(__file__).resolve().parents[3]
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


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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
    from .handhold_grip import blend_bones, load_validated_grip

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
    from .three_export import export_clip_json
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


def check_g00(*, repo: Path | None = None, require_phr03: bool = False) -> GateResult:
    """G00: pinned baseline + executable gate infra + archived RED defects."""
    root = Path(repo) if repo else REPO
    baseline = load_baseline()
    head = git_head(root)
    pin = baseline.get("baseline_engine_sha")
    evidence: dict[str, Any] = {"git_head": head, "baseline_sha": pin}

    pin_errs = verify_asset_pins(baseline, repo=root)
    if pin_errs:
        return _fail("g00", *pin_errs, evidence=evidence)

    # PHR-03 is required for later gates; G00 records availability without blocking
    # the baseline freeze when private store is absent (then g03+ BLOCKED).
    phr_errs = verify_private_phr03(baseline)
    evidence["phr03"] = {"ok": not phr_errs, "errors": phr_errs}
    if require_phr03 and phr_errs:
        return _blocked("g00", *phr_errs, evidence=evidence)

    # Demonstrate known RED detectors still return structured findings on tip.
    pose_red = detect_pose_position_drop(side="right")
    prop_red = detect_prop_mesh_mismatch()
    evidence["red_pose_position"] = pose_red
    evidence["red_prop_mesh"] = prop_red

    # Immutable pre-fix RED stays tracked; live detector snapshot goes private
    # so `hand-gates` does not dirty the git tree (issue #9).
    red_dir = EVIDENCE_ROOT / "g00"
    red_dir.mkdir(parents=True, exist_ok=True)
    pre_fix = red_dir / "baseline_red_pre_fix.json"
    live_dir = PRIVATE_EVIDENCE / "g00"
    live_dir.mkdir(parents=True, exist_ok=True)
    red_path = live_dir / "baseline_red_live.json"
    red_doc = {
        "engine_sha": head,
        "baseline_engine_sha": pin,
        "pose_position_drop": pose_red,
        "prop_mesh_mismatch": prop_red,
        "known_defects": baseline.get("known_baseline_defects_red"),
        "pre_fix_archive": str(pre_fix.relative_to(root)) if pre_fix.is_file() else None,
    }
    red_path.write_text(json.dumps(red_doc, indent=2), encoding="utf-8")
    evidence["red_archive"] = str(red_path)
    evidence["pre_fix_archive"] = str(pre_fix.relative_to(root)) if pre_fix.is_file() else None

    # G00 itself PASSes when pins + infra + RED archive exist.
    # Known defects being present is expected on the RED baseline — they do not
    # fail G00; they fail G01+/READY until fixed and re-evidenced.
    reasons = [
        "asset pins verified",
        f"RED archive written ({red_path.name})",
        f"pose_position_defect={pose_red['defect']}",
        f"prop_mesh_defect={prop_red['defect']}",
    ]
    if head != pin:
        reasons.append(
            f"WARNING: working HEAD {head[:12]} != frozen baseline {pin[:12]} "
            "(expected after fixes; G00 pin still verified against files)"
        )
    return _pass("g00", evidence=evidence, reasons=reasons)


def _load_gate_record(gate: str) -> GateResult | None:
    """Load a previously written gate result from evidence dir if present."""
    for base in (EVIDENCE_ROOT / gate, PRIVATE_EVIDENCE / gate):
        path = base / "result.json"
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return _fail(gate, f"corrupt result.json at {path}")
        status = str(doc.get("status") or "").upper()
        if status not in VALID_STATUSES:
            return _fail(gate, f"invalid status {status!r} in {path}")
        # Builder inventory is not a gate verdict — keep searching / fall through.
        if status in INVENTORY_STATUSES:
            continue
        # Bare PASS without raw_evidence / command is rejected.
        if status == "PASS":
            raw = doc.get("raw_evidence")
            cmd = doc.get("command")
            ev = doc.get("evidence") or {}
            # Accept evidence-borne package pins (check_g05 writes hashes into evidence).
            has_pin = bool(ev.get("zip_sha256") or ev.get("zip_relpath") or ev.get("manifest_sha256"))
            if not raw and not cmd and not doc.get("pytest_nodeids") and not has_pin:
                return _fail(
                    gate,
                    "PASS flag without raw_evidence/command/pytest_nodeids (fail-closed)",
                    evidence={"path": str(path)},
                )
        return GateResult(
            gate=gate,
            status=status,
            reasons=list(doc.get("reasons") or []),
            evidence=dict(doc.get("evidence") or {"record": str(path)}),
            exit_code=int(doc.get("exit_code") or (0 if status == "PASS" else 1)),
        )
    return None


def check_g01() -> GateResult:
    """G01: bone local position+quaternion transfer + prop GLB identity."""
    pose_red = detect_pose_position_drop(side="right")
    pose_left = detect_pose_position_drop(side="left")
    prop_red = detect_prop_mesh_mismatch()
    evidence = {"right": pose_red, "left": pose_left, "prop": prop_red}
    reasons: list[str] = []
    if pose_red["defect"]:
        reasons.append(
            f"RED-POSE-POSITION-DROP right: {pose_red['missing_position_count']} bones lack position"
        )
    if pose_left["defect"]:
        reasons.append(
            f"RED-POSE-POSITION-DROP left: {pose_left['missing_position_count']} bones lack position"
        )
    if prop_red["defect"]:
        reasons.append(
            f"RED-PROP-MESH-MISMATCH export_h={prop_red['export_prop_height_m']} "
            f"glb_h={prop_red['glb_height_m']} loads_glb={prop_red['app_loads_prop_glb_mesh']}"
        )
    rec = _load_gate_record("g01")
    if reasons:
        # Prefer live detector over stale PASS record.
        return _fail("g01", *reasons, evidence=evidence)
    if rec and rec.status == "PASS":
        return rec
    return _pass("g01", evidence=evidence, reasons=["position+prop parity detectors clean"])


def check_g02() -> GateResult:
    """G02: skinned full-hand mesh contact & <=2mm penetration on current grip-first bundle (issue #6)."""
    from .handhold_grip import load_grip_first_bundle
    from .skin_contact import evaluate_contact, run_contact_measure

    bundle = default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        return _blocked("g02", f"grip-first bundle missing: {bundle} — run g02cd_freeze.py")

    try:
        loaded = {}
        for side in ("right", "left"):
            b_bot = load_grip_first_bundle(bundle, side=side, prop_asset="medicine_bottle_cup_retarget")
            b_rea = load_grip_first_bundle(bundle, side=side, prop_asset="lab_reagent_cup_retarget")
            if b_bot["pose_sha256"] != b_rea["pose_sha256"]:
                return _fail("g02", f"{side}: bottle pose_sha256 != reagent pose_sha256")
            loaded[side] = b_bot
    except StoryPipeError as e:
        return _fail("g02", e.message, evidence={"error": e.as_dict()})

    evid_dir = _private_evidence_root() / "g02"
    evid_dir.mkdir(parents=True, exist_ok=True)
    try:
        right = run_contact_measure(
            side="right",
            bundle_dir=bundle,
            out_path=evid_dir / "contact_gripfirst_right.json",
        )
        left = run_contact_measure(
            side="left",
            bundle_dir=bundle,
            out_path=evid_dir / "contact_gripfirst_left.json",
        )
        neg = run_contact_measure(
            side="right",
            bundle_dir=bundle,
            out_path=evid_dir / "contact_gripfirst_right_offset15mm.json",
            mutate_offset_mm=15.0,
        )
    except StoryPipeError as e:
        return _blocked("g02", e.message, evidence={"error": e.as_dict()})

    reasons: list[str] = []
    reasons.extend(f"right:{x}" for x in evaluate_contact(right, expect_ok=True))
    reasons.extend(f"left:{x}" for x in evaluate_contact(left, expect_ok=True))
    reasons.extend(f"neg15mm:{x}" for x in evaluate_contact(neg, expect_ok=False))
    evidence = {
        "bundle_dir": str(bundle),
        "right_ok": right.get("ok"),
        "left_ok": left.get("ok"),
        "neg_ok": neg.get("ok"),
        "right_max_pen_mm": right.get("full_hand_max_penetration_mm"),
        "left_max_pen_mm": left.get("full_hand_max_penetration_mm"),
        "right_diameter_mm": loaded["right"]["compatibility"]["grip_diameter_mm"],
        "left_diameter_mm": loaded["left"]["compatibility"]["grip_diameter_mm"],
        "prop_diameter_mm": loaded["right"]["compatibility"]["prop_diameter_mm"],
        "right_fingers": right.get("contacting_bones"),
        "left_fingers": left.get("contacting_bones"),
        "paths": {
            "right": str(evid_dir / "contact_gripfirst_right.json"),
            "left": str(evid_dir / "contact_gripfirst_left.json"),
            "neg": str(evid_dir / "contact_gripfirst_right_offset15mm.json"),
        },
    }
    if reasons:
        return _fail("g02", *reasons, evidence=evidence)
    return _pass(
        "g02",
        evidence=evidence,
        reasons=[
            "grip-first L/R full-hand contact & <=2mm penetration PASS; bottle/reagent pose reuse verified; 15mm offset fails",
        ],
    )


def check_g03() -> GateResult:
    """G03: Katulu style / outline / forearm / grip-first bottle calibration (issue #7)."""
    phr = verify_private_phr03(load_baseline())
    if phr:
        return _blocked("g03", *phr, "Katulu calibration requires PHR-03")
    bundle = default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        return _blocked("g03", f"grip-first bundle missing: {bundle}")
    from .three_export import export_grip_first_clip_json
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = export_grip_first_clip_json(bundle, out_path=Path(td) / "j.json", side="right", n_frames=8)
    from .three_export import KATULU_G03_RENDERER_TOKENS, validate_katulu_g03_materials

    mats = doc.get("materials") or {}
    prop = doc.get("prop") or {}
    reasons = validate_katulu_g03_materials(mats)
    app_js = (REPO / "experimental/procedural-hand-three/src/app.js").read_text(encoding="utf-8")
    for tok in KATULU_G03_RENDERER_TOKENS:
        if tok not in app_js:
            reasons.append(f"missing {tok} in app.js")
    evidence = {
        "materials": mats,
        "prop_diameter_mm": prop.get("diameter_mm"),
        "phr03_ok": True,
        "bundle_dir": str(bundle),
    }
    if reasons:
        return _fail("g03", *reasons, evidence=evidence)
    return _pass("g03", evidence=evidence, reasons=["Katulu palette + outline + label + forearm + grip-first prop verified"])


def check_g04() -> GateResult:
    """G04: 7-phase motion, rigid place, 0-slip hold, lift & table clearance on current grip-first bundle (issue #8)."""
    from .handhold_grip import _mat_from_trs, _mat_mul
    from .three_export import export_grip_first_clip_json
    import math
    import tempfile

    bundle = default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        return _blocked("g04", f"grip-first bundle missing: {bundle}")

    def det3(m: list[float]) -> float:
        a = [[m[0], m[4], m[8]], [m[1], m[5], m[9]], [m[2], m[6], m[10]]]
        return (
            a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
            - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
            + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0])
        )

    with tempfile.TemporaryDirectory() as td:
        doc = export_grip_first_clip_json(bundle, out_path=Path(td) / "g04.json", side="right", n_frames=36, fps=24)
    frames = doc["frames"]
    oih = doc["grip"]["objectInHandBone"]
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    approach = [f for f in frames if f["phase"] == "approach"]
    place = [f for f in frames if f["phase"] == "place"]
    hold_y = [f["prop_world"][13] for f in frames if f["phase"] == "hold"]
    lift_y = [f["prop_world"][13] for f in frames if f["phase"] == "lift"]
    reasons: list[str] = []
    if len(approach) < 2 or approach[0]["hand_world"] == approach[-1]["hand_world"]:
        reasons.append("approach phase static (no hand motion)")
    for f in place:
        if abs(det3(f["hand_world"]) - 1.0) > 1e-3:
            reasons.append(f"place frame {f['i']} non-rigid det3={det3(f['hand_world']):.4f}")
            break
    if not hold_y or not lift_y or max(lift_y) - min(hold_y) < 0.01:
        reasons.append("lift does not raise prop >=10mm vs hold")
    max_slip_mm = 0.0
    for f in frames:
        if f.get("linked"):
            exp = _mat_mul(f["hand_world"], t_oih)
            slip = math.sqrt(sum((f["prop_world"][k] - exp[k]) ** 2 for k in (12, 13, 14))) * 1000.0
            max_slip_mm = max(max_slip_mm, slip)
    if max_slip_mm > 0.1:
        reasons.append(f"hold slip {max_slip_mm:.4f}mm > 0.1mm")
    evidence = {
        "bundle_dir": str(bundle),
        "approach_frames": len(approach),
        "place_frames": len(place),
        "lift_delta_m": (max(lift_y) - min(hold_y)) if hold_y and lift_y else None,
        "max_slip_mm": round(max_slip_mm, 6),
    }
    if reasons:
        return _fail("g04", *reasons, evidence=evidence)
    return _pass("g04", evidence=evidence, reasons=["grip-first approach moves; place rigid; lift>=10mm; 0-slip hold"])


def _resolve_package_zip(raw: dict) -> Path | None:
    review_dir = os.environ.get("STORYPIPE_REVIEW_DIR")
    priv = _private_evidence_root()
    cands: list[Path] = []
    if raw.get("zip_relpath"):
        if review_dir:
            cands.append(Path(review_dir) / str(raw["zip_relpath"]))
        cands.append(priv / str(raw["zip_relpath"]))
    if raw.get("zip"):
        p_zip = Path(str(raw["zip"])).expanduser()
        cands.append(p_zip)
        if review_dir:
            cands.append(Path(review_dir) / p_zip.name)
    for c in cands:
        if c.is_file():
            return c
    return None


def _is_bare_pass_record(doc: dict) -> bool:
    """PASS with no raw package pin, command, or pytest ids. BUILT inventory is not this."""
    status = str(doc.get("status") or "").upper()
    if status != "PASS":
        return False
    raw = doc.get("raw_evidence") or {}
    if isinstance(raw, dict) and (raw.get("zip_sha256") or raw.get("manifest_sha256") or raw.get("zip_relpath")):
        return False
    if doc.get("command") or doc.get("pytest_nodeids"):
        return False
    ev = doc.get("evidence") or {}
    if isinstance(ev, dict) and (ev.get("zip_sha256") or ev.get("zip_relpath") or ev.get("manifest_sha256")):
        return False
    return True


def _g05_record_dirs() -> list[Path]:
    """Record directories. A patched evidence root is used alone so a real inventory cannot hide a fixture."""
    isolated = (
        EVIDENCE_ROOT != _PUBLIC_EVIDENCE_DEFAULT or PRIVATE_EVIDENCE != _PRIVATE_EVIDENCE_DEFAULT
    )
    if isolated:
        dirs: list[Path] = []
        if PRIVATE_EVIDENCE != _PRIVATE_EVIDENCE_DEFAULT:
            dirs.append(PRIVATE_EVIDENCE / "g05")
        if EVIDENCE_ROOT != _PUBLIC_EVIDENCE_DEFAULT:
            dirs.append(EVIDENCE_ROOT / "g05")
        return dirs
    return [_private_evidence_root() / "g05", EVIDENCE_ROOT / "g05"]


def _select_g05_record() -> tuple[Path | None, dict | None, str | None]:
    """Pick the G05 document. Returns ``(path, doc, error)``."""
    rec_env = os.environ.get("STORYPIPE_G05_RECORD")
    if rec_env:
        candidates = [Path(rec_env).expanduser()]
    else:
        candidates = []
        for directory in _g05_record_dirs():
            candidates.append(directory / "package_inventory.json")
            candidates.append(directory / "result.json")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            return path, None, f"corrupt G05 record: {e}"
        return path, doc, None
    return None, None, None


def check_g05() -> GateResult:
    """G05: reproducible portable package pinned strictly to current HEAD + SHA256 verified (issue #9)."""
    # Bare PASS is FAIL, not BLOCKED. BUILT inventory is not that verdict.
    _rec_path, doc, parse_err = _select_g05_record()
    if parse_err:
        return _blocked("g05", parse_err)
    if doc is not None and _is_bare_pass_record(doc):
        return _fail(
            "g05",
            "PASS flag without raw_evidence/command/pytest_nodeids (fail-closed)",
            evidence={"path": str(_rec_path)},
        )

    # Always re-verify against immutable package_inventory.json — do not sticky-fail on a
    # previous write_gate_result that lacked raw_evidence (C2 builder/check separation).

    lock = REPO / "experimental/procedural-hand-three/package-lock.json"
    reasons: list[str] = []
    if not lock.is_file():
        reasons.append("package-lock.json missing (npm ci pin required)")
    elif "storypipe-private" in lock.read_text(encoding="utf-8"):
        reasons.append("package-lock.json references storypipe-private")
    for g in ("g00", "g01", "g02", "g03", "g04"):
        r_g = run_gate(g)
        if r_g.status != "PASS":
            reasons.append(f"prerequisite {g}={r_g.status}")
    if reasons:
        return _blocked("g05", *reasons)

    if doc is None or _rec_path is None:
        missing_at = _private_evidence_root() / "g05" / "package_inventory.json"
        return _blocked("g05", f"G05 package record missing at {missing_at} — run build_grokbot_review_package.py")
    rec_path = _rec_path

    head = git_head()
    rec_sha = str(doc.get("engine_sha") or "")
    if rec_sha != head:
        return _blocked(
            "g05",
            f"stale G05 record: engine_sha={rec_sha[:12]} != current HEAD={head[:12]}",
            evidence={"record_sha": rec_sha, "head": head},
        )

    raw = doc.get("raw_evidence") or {}
    zip_sha_expect = str(raw.get("zip_sha256") or "")
    manifest_sha_expect = str(raw.get("manifest_sha256") or "")
    if not zip_sha_expect or not manifest_sha_expect:
        return _blocked("g05", "G05 record missing zip_sha256 or manifest_sha256")

    zip_path = _resolve_package_zip(raw)
    if zip_path is None:
        return _blocked(
            "g05",
            f"G05 portable package ZIP missing/unreachable: {raw.get('zip_relpath') or raw.get('zip')}",
        )
    actual_zip_sha = _sha256(zip_path)
    if actual_zip_sha != zip_sha_expect:
        return _blocked(
            "g05",
            f"G05 ZIP sha256 mismatch: got={actual_zip_sha[:12]} != expected={zip_sha_expect[:12]}",
            evidence={"zip": str(zip_path), "actual": actual_zip_sha, "expected": zip_sha_expect},
        )

    # Verify manifest.json, SHA256SUMS.txt, inner g02cd/SHA256SUMS.txt, required artifacts & zero /Users/ paths
    import tempfile
    import zipfile

    # C2: all nine review roles — six G04 views + three spatial sequences (not only two q34 clips).
    # G04 views 48f@24fps; ten-stage spatial 120f@24fps; behind-body 48f@24fps.
    review_role_contract = {
        "g03_g04/g04_right_front_48f.mp4": (48, 24.0),
        "g03_g04/g04_right_q34_48f.mp4": (48, 24.0),
        "g03_g04/g04_right_side_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_front_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_q34_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_side_48f.mp4": (48, 24.0),
        "spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4": (120, 24.0),
        "spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4": (120, 24.0),
        "spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4": (48, 24.0),
    }
    required_review_mp4s = (
        "g03_g04/g04_right_front_48f.mp4",
        "g03_g04/g04_right_q34_48f.mp4",
        "g03_g04/g04_right_side_48f.mp4",
        "g03_g04/g04_left_front_48f.mp4",
        "g03_g04/g04_left_q34_48f.mp4",
        "g03_g04/g04_left_side_48f.mp4",
        "spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4",
        "spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4",
        "spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4",
    )
    required_members = (
        "manifest.json",
        "SHA256SUMS.txt",
        "g02cd/summary.json",
        "g02cd/SHA256SUMS.txt",
        "g03_g04/g04_hold_contacts.json",
        "g03_g04/g04_left_hold_contacts.json",
        "spatial_hand_arm/spatial_acceptance_report.json",
        *required_review_mp4s,
    )

    def _validate_review_mp4_bytes(rel: str, payload: bytes) -> str | None:
        """Reject empty/stub/corrupt/underspec members. Decodes via ffprobe (fail-closed).

        Review contract: H.264, >=320px on both axes, ~48 frames (G04 view clips /
        spatial sequences are never 64x64 synthetic blacks).
        """
        if len(payload) < 256:
            return f"{rel}: too small ({len(payload)} bytes) — empty/stub MP4 rejected"
        # Minimal ISO BMFF / ftyp presence (real containers); reject bare ASCII stubs.
        if b"ftyp" not in payload[:64] and b"ftyp" not in payload[:256]:
            return f"{rel}: missing ftyp box — not a decodable MP4 container"
        with tempfile.TemporaryDirectory(prefix="g05_mp4_") as td:
            tmp = Path(td) / "clip.mp4"
            tmp.write_bytes(payload)
            try:
                proc = subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_streams",
                        "-show_format",
                        "-of",
                        "json",
                        str(tmp),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
            except FileNotFoundError:
                return f"{rel}: ffprobe not available — cannot validate media"
            except subprocess.TimeoutExpired:
                return f"{rel}: ffprobe timed out"
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "").strip()[:240]
                return f"{rel}: ffprobe failed ({proc.returncode}): {err or 'no stderr'}"
            try:
                meta = json.loads(proc.stdout or "{}")
            except json.JSONDecodeError:
                return f"{rel}: ffprobe returned non-JSON"
            streams = meta.get("streams") or []
            vstreams = [s for s in streams if s.get("codec_type") == "video"]
            if not vstreams:
                return f"{rel}: no video stream"
            vs = vstreams[0]
            codec = str(vs.get("codec_name") or "").lower()
            if codec not in {"h264", "avc1"}:
                return f"{rel}: codec {codec or '?'} rejected — review MP4s must be H.264"
            try:
                width = int(vs.get("width") or 0)
                height = int(vs.get("height") or 0)
            except (TypeError, ValueError):
                width = height = 0
            if width < 320 or height < 320:
                return f"{rel}: resolution {width}x{height} too small — unknown/synthetic source"
            fmt = meta.get("format") or {}
            try:
                duration = float(fmt.get("duration") or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
            nb_raw = vs.get("nb_frames")
            nb: int | None = None
            if nb_raw is not None:
                try:
                    nb = int(nb_raw)
                except (TypeError, ValueError):
                    nb = None
            def _stream_fps(stream: dict) -> float:
                rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1")
                if "/" in rate:
                    num_s, den_s = rate.split("/", 1)
                    try:
                        den = float(den_s)
                        return float(num_s) / den if den else 0.0
                    except ValueError:
                        return 0.0
                try:
                    return float(rate)
                except ValueError:
                    return 0.0

            fps = _stream_fps(vs)
            if nb is None and duration > 0 and fps > 0:
                nb = int(round(duration * fps))
            expect = review_role_contract.get(rel)
            if expect is None:
                return f"{rel}: no review-role frame/fps contract"
            exp_frames, exp_fps = expect
            if nb != exp_frames:
                return f"{rel}: nb_frames={nb} != contract {exp_frames} @ {exp_fps:.0f}fps"
            if abs(fps - exp_fps) > 0.51:
                return f"{rel}: fps={fps:.3f} != contract {exp_fps:.0f}"
        return None

    def _source_mp4_mismatch(rel: str, payload: bytes) -> str | None:
        """Reject ZIP members whose bytes are not pinned in the private review stage.

        Unknown/synthetic content (valid MP4 but never produced by the builder stage)
        must fail closed — matches probe case nine_wrong_content.
        """
        stage = _private_evidence_root() / "grokbot_review_stage" / rel
        if not stage.is_file():
            return f"{rel}: unknown source — missing private stage pin at grokbot_review_stage/{rel}"
        if _sha256(stage) != hashlib.sha256(payload).hexdigest():
            return f"{rel}: source pin mismatch vs grokbot_review_stage/{rel}"
        return None

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        missing_req = [m for m in required_members if m not in names]
        if missing_req:
            return _blocked("g05", f"G05 ZIP missing required members: {missing_req}")
        m_bytes = zf.read("manifest.json")
        actual_manifest_sha = hashlib.sha256(m_bytes).hexdigest()
        if actual_manifest_sha != manifest_sha_expect:
            return _blocked("g05", "G05 ZIP manifest.json sha256 mismatch")
        if "/Users/" in m_bytes.decode("utf-8", errors="replace"):
            return _blocked("g05", "G05 ZIP manifest.json contains non-portable /Users/ path")
        m_doc = json.loads(m_bytes.decode("utf-8"))
        if m_doc.get("engine_sha") != head:
            return _blocked("g05", f"G05 ZIP manifest engine_sha {m_doc.get('engine_sha')} != HEAD {head}")

        files_list = m_doc.get("files") or []
        if not isinstance(files_list, list) or not files_list:
            return _blocked("g05", "G05 ZIP manifest missing non-empty files[] inventory")
        for row in files_list:
            rel = str(row.get("path") or "")
            exp_h = str(row.get("sha256") or "")
            if rel not in names or not exp_h:
                return _blocked("g05", f"G05 ZIP missing/incomplete manifest file entry: {rel}")
            if hashlib.sha256(zf.read(rel)).hexdigest() != exp_h:
                return _blocked("g05", f"G05 ZIP member sha256 mismatch: {rel}")

        def _verify_sums_text(sums_member: str, prefix: str = "") -> str | None:
            raw_txt = zf.read(sums_member).decode("utf-8", errors="replace")
            lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            if not lines:
                return f"{sums_member} is empty"
            for ln in lines:
                parts = ln.split(None, 1)
                if len(parts) != 2:
                    return f"malformed line in {sums_member}: {ln}"
                exp_h, rel = parts[0], parts[1].lstrip("./")
                full = f"{prefix}{rel}"
                if full not in names:
                    return f"{sums_member} lists missing member: {full}"
                if hashlib.sha256(zf.read(full)).hexdigest() != exp_h:
                    return f"{sums_member} sha256 mismatch for {full}"
            return None

        if err := _verify_sums_text("SHA256SUMS.txt", ""):
            return _blocked("g05", f"G05 ZIP {err}")
        if err := _verify_sums_text("g02cd/SHA256SUMS.txt", "g02cd/"):
            return _blocked("g05", f"G05 ZIP {err}")

        for check_json in (
            "spatial_hand_arm/spatial_acceptance_report.json",
            "g03_g04/right_render/manifest.json",
            "g03_g04/left_render/manifest.json",
        ):
            if check_json in names and "/Users/" in zf.read(check_json).decode("utf-8", errors="replace"):
                return _blocked("g05", f"G05 ZIP {check_json} contains non-portable /Users/ path")

        media_errors: list[str] = []
        role_digests: list[str] = []
        for mp4_rel in required_review_mp4s:
            payload = zf.read(mp4_rel)
            role_digests.append(hashlib.sha256(payload).hexdigest())
            media_err = _validate_review_mp4_bytes(mp4_rel, payload)
            if media_err:
                media_errors.append(media_err)
                continue
            src_err = _source_mp4_mismatch(mp4_rel, payload)
            if src_err:
                media_errors.append(src_err)
        if len(set(role_digests)) < len(required_review_mp4s):
            media_errors.append(
                "review MP4s are not content-distinct "
                f"({len(set(role_digests))}/{len(required_review_mp4s)} unique) — "
                "identical or synthetic clips rejected"
            )
        if media_errors:
            return _blocked("g05", "G05 ZIP media validation failed", evidence={"media": media_errors})

    return _pass(
        "g05",
        evidence={
            "engine_sha": head,
            "zip_relpath": raw.get("zip_relpath") or zip_path.name,
            "zip_sha256": actual_zip_sha,
            "manifest_sha256": actual_manifest_sha,
        },
        reasons=["G00-G04 live PASS + portable ZIP + manifest verified for current HEAD"],
    )


def check_g06_mesh_environment() -> GateResult:
    """Technical preflight for mandatory VTK mesh QC (manifest empty HOME must BLOCK, not skip)."""
    from .spatial_mesh_qc import preflight_mesh_qc_environment

    errs = preflight_mesh_qc_environment()
    if errs:
        return _blocked("g06", *errs, evidence={"check": "mesh_environment"})
    return _pass("g06", evidence={"check": "mesh_environment"}, reasons=["mesh QC environment runnable"])


def check_g06() -> GateResult:
    rec = _load_gate_record("g06")
    if rec:
        return rec
    env = check_g06_mesh_environment()
    if env.status == "BLOCKED":
        return env
    return _blocked(
        "g06",
        "WAITING_HUMAN / independent GrokBot VISUAL PASS required (issue #10); no self-approval",
    )


def check_g07() -> GateResult:
    rec = _load_gate_record("g07")
    if rec:
        return rec
    return _blocked("g07", "production integration blocked until g06 human approval (issue #11)")


CHECKERS = {
    "g00": check_g00,
    "g01": check_g01,
    "g02": check_g02,
    "g03": check_g03,
    "g04": check_g04,
    "g05": check_g05,
    "g06": check_g06,
    "g07": check_g07,
}


def run_gate(gate: str, **kwargs) -> GateResult:
    g = gate.lower().strip()
    if g not in CHECKERS:
        raise StoryPipeError("GATE_UNKNOWN", f"unknown gate {gate!r}; expected {GATE_IDS}", stage="gate")
    fn = CHECKERS[g]
    if g == "g00":
        return fn(**kwargs)  # type: ignore[misc]
    return fn()  # type: ignore[misc]


def write_gate_result(result: GateResult, *, private: bool = False) -> Path:
    base = (PRIVATE_EVIDENCE if private else EVIDENCE_ROOT) / result.gate
    base.mkdir(parents=True, exist_ok=True)
    path = base / "result.json"
    doc = result.to_dict()
    doc["schema"] = "storypipe.hand_integration.gate_result/1.0"
    # Persist package pins as raw_evidence so later loads are not fail-closed as "bare PASS".
    if result.status == "PASS" and result.gate == "g05" and not doc.get("raw_evidence"):
        ev = dict(result.evidence or {})
        if ev.get("zip_sha256") or ev.get("zip_relpath"):
            doc["raw_evidence"] = {
                "zip_relpath": ev.get("zip_relpath"),
                "zip_sha256": ev.get("zip_sha256"),
                "manifest_sha256": ev.get("manifest_sha256"),
            }
            doc["engine_sha"] = ev.get("engine_sha")
    # Never overwrite immutable builder inventory.
    inv = base / "package_inventory.json"
    if inv.is_file() and path.resolve() == inv.resolve():
        path = base / "check_result.json"
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


def aggregate(
    *,
    gates: tuple[str, ...] | None = None,
    mode: str = "ready",
    allow_dirty: bool = False,
) -> dict[str, Any]:
    """Aggregate gate results. Fail closed.

    mode:
      - ``matrix``: report all requested gates, exit 0 only if none FAIL (BLOCKED ok)
      - ``ready``: READY_FOR_REVIEW requires TECHNICAL_READY all PASS; else not ready
      - ``production``: all g00–g07 PASS including human g06
    """
    wanted = gates or GATE_IDS
    results: dict[str, GateResult] = {}
    for g in wanted:
        results[g] = run_gate(g)

    head = git_head()
    dirty = git_dirty()
    matrix = {g: results[g].to_dict() for g in wanted}

    blocking_reasons: list[str] = []
    if dirty and not allow_dirty and mode in ("ready", "production"):
        blocking_reasons.append("dirty git tree — refuse READY/production")

    def _status_blocks_ready(st: str) -> bool:
        return st in BLOCKING

    ready_ok = True
    for g in TECHNICAL_READY:
        st = results[g].status if g in results else "NOT_IMPLEMENTED"
        if _status_blocks_ready(st):
            ready_ok = False
            blocking_reasons.append(f"{g}={st}")

    prod_ok = ready_ok
    for g in ("g06", "g07"):
        st = results[g].status if g in results else "NOT_IMPLEMENTED"
        if st != "PASS":
            prod_ok = False
            if mode == "production":
                blocking_reasons.append(f"{g}={st}")

    # Reject SKIP anywhere in required set.
    for g, r in results.items():
        if r.status == "SKIP" and g in (TECHNICAL_READY if mode != "production" else GATE_IDS):
            ready_ok = False
            prod_ok = False
            blocking_reasons.append(f"{g}=SKIP (required checks may not skip)")

    if mode == "ready":
        status = "READY_FOR_REVIEW" if ready_ok and not blocking_reasons else "NOT_READY"
        ok = status == "READY_FOR_REVIEW"
    elif mode == "production":
        status = "PRODUCTION_OK" if prod_ok and not blocking_reasons else "NOT_READY"
        ok = status == "PRODUCTION_OK"
    else:
        # matrix: exit non-zero if any FAIL (BLOCKED/NOT_IMPLEMENTED reported but exit 0
        # only when no FAIL — still useful for dashboards)
        any_fail = any(r.status == "FAIL" for r in results.values())
        status = "MATRIX_FAIL" if any_fail else "MATRIX_OK"
        ok = not any_fail

    exit_code = 0 if ok else 1
    return {
        "ok": ok,
        "status": status,
        "mode": mode,
        "engine_sha": head,
        "dirty": dirty,
        "matrix": matrix,
        "blocking_reasons": blocking_reasons,
        "visual_external": "separate — GrokBot/human PASS not implied by technical READY",
        "exit_code": exit_code,
    }


def assert_evidence_record_valid(doc: dict) -> list[str]:
    """Negative-test helper: list violations for a claimed gate evidence doc."""
    errs: list[str] = []
    status = str(doc.get("status") or "").upper()
    if status == "SKIP":
        errs.append("SKIP not allowed for required gate evidence")
    if status == "PASS":
        if not doc.get("raw_evidence") and not doc.get("command") and not doc.get("pytest_nodeids"):
            errs.append("PASS without raw evidence")
        if doc.get("pass_flag_only"):
            errs.append("bare pass_flag_only rejected")
        eng = doc.get("engine_sha")
        if eng and eng != git_head() and doc.get("require_current_head", True):
            # Stale relative to HEAD when require_current_head
            if doc.get("stale_ok"):
                pass
            else:
                # Only error when explicitly marked as claiming current tip
                if doc.get("claims_current_tip"):
                    errs.append(f"stale engine_sha {eng} != HEAD")
        expect_hash = doc.get("artifact_sha256_expected")
        art = doc.get("artifact_path")
        if expect_hash and art:
            p = Path(str(art)).expanduser()
            if not p.is_file():
                errs.append(f"artifact missing: {art}")
            elif _sha256(p) != expect_hash:
                errs.append("artifact sha256 mismatch (stale/manipulated)")
    if "engine_sha_expected" in doc and doc.get("engine_sha") != doc["engine_sha_expected"]:
        errs.append("wrong commit/hash vs expected")
    return errs
