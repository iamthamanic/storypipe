"""Series gates against katulu-series rig2 @ 154012d (v2.17) — model-free; no character drawing edits.

Validates plans, checks joint-follow landmarks on a posed S2 frame, and records outfit/hand inventory.
Prefer this script over `python -c` (multiprocessing-safe).
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib")

SP = Path("/Users/halteverbotsocialmacpro/Desktop/arsvivai/2-DEV-PROJEKTE/storypipe-aqf")
SERIES = Path("/Users/halteverbotsocialmacpro/storypipe-private/katulu-series-rig2")
OUT = Path("/Users/halteverbotsocialmacpro/storypipe-private/evidence-0.8.1-rig2/docs/aqf_v217_gates.json")

sys.path.insert(0, str(SP / "src"))


def main() -> int:
    from storypipe.project import Project
    from storypipe.library import Library
    from storypipe.episode import validate_plan_doc, load_episode
    from storypipe.preflight import preflight
    from storypipe import rigmotion as rm
    from storypipe.compose import actor_landmarks
    from storypipe.svgsafe import tag, append_parts, read_svg
    import xml.etree.ElementTree as ET

    report: dict = {"series": str(SERIES), "engine": str(SP), "ok": True, "plans": {}, "anchors": {}, "inventory": {}}
    proj = Project.load(SERIES)
    lib = Library(SERIES / "library", proj)
    rig = lib.rig("katulu_rig2")

    outfits = sorted((rig.get("outfits") or {}))
    hands = sorted((rig.get("hands") or {}))
    parts_hands = sorted((rig.get("parts") or {}).get("hand_r") or {})
    variants = {}
    for oname, o in (rig.get("outfits") or {}).items():
        for ang, vs in (o.get("views") or {}).items():
            if vs.get("variants"):
                variants.setdefault(oname, {})[ang] = sorted(
                    f"{p}/{v}" for p, t in vs["variants"].items() for v in t
                )
    report["inventory"] = {
        "outfits": outfits,
        "hand_glyphs": len(hands),
        "hand_r_part_variants": parts_hands,
        "outfit_variants_authored": variants,
        "independent_hand_lib": (SERIES / "library/hands/independent_v1/catalog.json").exists(),
        "joints": sorted((rig.get("skeleton") or {}).get("joints") or {}),
        "anchors": sorted(rig.get("anchors") or {}),
    }

    plans = [
        "episodes/RIG2_S2.plan.json",
        "episodes/RIG2_MT_S3_suit.plan.json",
        "episodes/RIG2_MT_S3_turtleneck.plan.json",
        "episodes/RIG2_S3.plan.json",
    ]
    for rel in plans:
        path = SERIES / rel
        entry: dict = {"path": rel}
        try:
            data = json.loads(path.read_text())
            errs, warns = validate_plan_doc(data, proj, lib)
            entry["validate"] = {"errors": errs[:12], "warnings": warns[:8], "ok": not errs}
            if errs:
                report["ok"] = False
            ep, _ = load_episode(path, proj, lib)
            pf = preflight(ep, proj, lib)
            entry["preflight"] = {
                "ok": pf.get("ok"),
                "render_ready": pf.get("render_ready"),
                "blocked": (pf.get("blocked") or [])[:8] if isinstance(pf, dict) else None,
            }
            if not pf.get("ok"):
                # Asset gaps are ND; do not fail the engine gate solely on preflight art.
                entry["preflight_note"] = "preflight not ok (likely ND/asset); recorded"
        except Exception as e:
            entry["error"] = f"{type(e).__name__}: {e}"
            report["ok"] = False
        report["plans"][rel] = entry

    # Landmark motion: pose arm joints and confirm right_hand follows hand_r (SPX-19).
    try:
        angle = "three_quarter_right"
        base_aid = f"character/katulu_rig2/{angle}/base"
        if not lib.has(base_aid):
            raise RuntimeError(f"missing {base_aid}")

        def posed_landmarks(joint_deg: float):
            _e, pth = lib.resolve(base_aid)
            gb = ET.Element(tag("g"))
            append_parts(gb, pth, "t_b")
            outfit = "labcoat"
            if outfit in (rig.get("outfits") or {}):
                def oload(nm, _o=outfit, _a=angle):
                    aid = f"character/katulu_rig2/outfit/{_o}/{_a}/{nm}"
                    if not lib.has(aid):
                        return None
                    return list(read_svg(lib.resolve(aid)[1]))
                rm.apply_outfit(gb, "t_b", rig, angle, outfit, oload)
            spec = {"joints": {"upper_arm_r": joint_deg * 0.4, "fore_arm_r": joint_deg}}
            res = rm.apply_pose(gb, "t_b", rig, angle, spec, rm.motion([], 1), {}, None)
            info = {"rig": rig, "angle": angle, "res": res, "W": rm.I,
                    "A": (2.2, 0.0, 0.0), "group": gb}
            return actor_landmarks(info)

        a0 = posed_landmarks(0.0)
        a1 = posed_landmarks(45.0)
        rh0, rh1 = a0.get("right_hand"), a1.get("right_hand")
        j0, j1 = a0.get("joint:hand_r"), a1.get("joint:hand_r")

        def dist(u, v):
            if not u or not v:
                return None
            return ((u[0] - v[0]) ** 2 + (u[1] - v[1]) ** 2) ** 0.5

        report["anchors"] = {
            "right_hand_rest": rh0, "right_hand_posed": rh1,
            "joint_hand_r_rest": j0, "joint_hand_r_posed": j1,
            "right_hand_delta_px": dist(rh0, rh1),
            "joint_delta_px": dist(j0, j1),
            "spx19_pass": bool(rh0 and rh1 and dist(rh0, rh1) and dist(rh0, rh1) > 5.0),
        }
        if not report["anchors"]["spx19_pass"]:
            report["ok"] = False
    except Exception as e:
        report["anchors"] = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
        report["ok"] = False

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
