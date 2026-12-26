"""G03 and G04 gate checks."""
from __future__ import annotations

from .core import load_baseline

from pathlib import Path

from .core import GateResult, REPO, _blocked, _fail, _pass, default_grip_first_bundle


def _gc():
    from storypipe.procedural import gate_check as _m
    return _m


def check_g03() -> GateResult:
    """G03: Katulu style / outline / forearm / grip-first bottle calibration (issue #7)."""
    phr = _gc().verify_private_phr03(load_baseline())
    if phr:
        return _blocked("g03", *phr, "Katulu calibration requires PHR-03")
    bundle = default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        return _blocked("g03", f"grip-first bundle missing: {bundle}")
    from ..three_export import export_grip_first_clip_json
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        doc = export_grip_first_clip_json(bundle, out_path=Path(td) / "j.json", side="right", n_frames=8)
    from ..three_export import KATULU_G03_RENDERER_TOKENS, validate_katulu_g03_materials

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
    from ..handhold_grip import _mat_from_trs, _mat_mul
    from ..three_export import export_grip_first_clip_json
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
