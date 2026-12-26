"""G00..G02 gate checks and record loader."""
from __future__ import annotations

from ...errors import StoryPipeError
from .core import INVENTORY_STATUSES, VALID_STATUSES, _private_evidence_root
from typing import Any

import json
from pathlib import Path

from .core import GateResult, REPO, _blocked, _fail, _pass, default_grip_first_bundle, detect_pose_position_drop, detect_prop_mesh_mismatch, git_head, load_baseline, verify_asset_pins


def _gc():
    from storypipe.procedural import gate_check as _m
    return _m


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
    phr_errs = _gc().verify_private_phr03(baseline)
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
    red_dir = _gc().EVIDENCE_ROOT / "g00"
    red_dir.mkdir(parents=True, exist_ok=True)
    pre_fix = red_dir / "baseline_red_pre_fix.json"
    live_dir = _gc().PRIVATE_EVIDENCE / "g00"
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
    for base in (_gc().EVIDENCE_ROOT / gate, _gc().PRIVATE_EVIDENCE / gate):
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
    from ..handhold_grip import load_grip_first_bundle
    from ..skin_contact import evaluate_contact, run_contact_measure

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
