"""Structural validation for rig skeletons, poses, key-poses, and attachments (extracted from rigmotion.py)."""
from __future__ import annotations

from .attach import anchor_point, path_points
from ..svgsafe import tag

POSE_KEYS = {"limbs", "hands", "front", "torso", "head", "root", "parts", "angles", "joints", "head_scale", "ik", "painted"}
KEY_FIELDS = {"pose", "frames", "kind", "tween", "ease", "via", "moving_hold", "painted", "detach"}


def validate_rig(rig: dict) -> list[str]:
    """Structural checks for skeleton / pose data (no art judgement)."""
    from .joints import joint_order
    from .specs import JOINT_CHANNELS, pose_names
    from .pose import LIMB_SCALES
    errs = []
    sk = rig.get("skeleton")
    poses = rig.get("poses", ["neutral"])
    if sk is not None:
        if not isinstance(sk, dict):
            return ["skeleton must be an object"]
        for k in ("hip", "neck"):
            v = sk.get(k)
            if v is not None and not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)):
                errs.append(f"skeleton.{k} must be [x, y]")
        if not isinstance(sk.get("limbs", {}), dict):
            errs.append("skeleton.limbs must be an object")
        joints = sk.get("joints") or {}
        if not isinstance(joints, dict):
            errs.append("skeleton.joints must be an object")
            joints = {}
        hand_ids = {ld.get("hand") for ld in (sk.get("limbs") or {}).values() if isinstance(ld, dict)}
        for jn, jd in joints.items():
            if not isinstance(jd, dict):
                errs.append(f"joint {jn} must be an object")
                continue
            par = jd.get("parent", "upper")
            if par not in joints and par not in ("root", "upper", "head") and par not in hand_ids:
                errs.append(f"joint {jn}: parent {par} is not a joint, root, upper, head or a hand")
            pv = jd.get("pivot")
            for v in ([pv] if isinstance(pv, list) else list((pv or {}).values()) if isinstance(pv, dict) else [pv]):
                if v is not None and not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)):
                    errs.append(f"joint {jn}: pivot must be [x, y] or {{view: [x, y]}}")
            sec = jd.get("secondary")
            if sec is not None:
                if jd.get("part", jn) in hand_ids or jn in hand_ids:
                    errs.append(f"joint {jn}: a hand cannot be a secondary joint (grips belong to the primary pass)")
                if not isinstance(sec, dict) or sec.get("driver") not in ("torso", "head", "root_x", "root_y"):
                    errs.append(f"joint {jn}: secondary.driver must be torso | head | root_x | root_y")
                else:
                    for k, lo, hi in (("gain", -20.0, 20.0), ("delay", 0, 24), ("decay", 0.5, 48), ("max_deg", 0, 90)):
                        v = sec.get(k)
                        if v is not None and (not isinstance(v, (int, float)) or not lo <= v <= hi):
                            errs.append(f"joint {jn}: secondary.{k} must be a number in [{lo}, {hi}]")
        try:
            joint_order(joints)
        except ValueError as e:
            errs.append(str(e))
        for ang, v in (sk.get("necks") or {}).items():
            if not (isinstance(v, list) and len(v) == 2):
                errs.append(f"skeleton.necks.{ang} must be [x, y]")
    if isinstance(poses, dict):
        limbs = set((sk or {}).get("limbs", {}))
        hands = set(rig.get("hands") or {})
        parts_map = rig.get("parts") or {}
        for name, spec in poses.items():
            if not isinstance(spec, dict):
                errs.append(f"pose {name} must be an object")
                continue
            no_sk_allowed = {"painted", "angles", "ik", "hands", "parts"} if rig.get("painted_parts") else {"painted", "angles"}
            if spec and sk is None and set(spec) - no_sk_allowed:
                errs.append(f"pose {name} has joint data but the rig has no skeleton")
            for k in sorted(set(spec) - POSE_KEYS):
                errs.append(f"pose {name}: unknown key {k} (allowed: {', '.join(sorted(POSE_KEYS))})")
            for part in [spec] + list((spec.get("angles") or {}).values()):
                for lid, j in (part.get("limbs") or {}).items():
                    if lid not in limbs:
                        errs.append(f"pose {name}: limb {lid} not in skeleton.limbs")
                    for jn, v in (j or {}).items():
                        if jn in LIMB_SCALES:
                            if not isinstance(v, (int, float)) or not 0.2 <= v <= 2.0:
                                errs.append(f"pose {name}: {lid}.{jn} must be a factor in [0.2, 2.0]")
                        elif jn not in ("shoulder", "elbow") or not isinstance(v, (int, float)) or abs(v) > 360:
                            errs.append(f"pose {name}: {lid}.{jn} must be shoulder/elbow degrees or one of {LIMB_SCALES}")
                for hid, shape in (part.get("hands") or {}).items():
                    part_key = "hand_r" if hid == "right_hand" else "hand_l" if hid == "left_hand" else hid
                    if (
                        shape not in hands
                        and shape not in (parts_map.get(part_key) or {})
                        and shape not in (parts_map.get(hid) or {})
                    ):
                        errs.append(f"pose {name}: hand shape {shape} not in rig hands")
                for k in ("torso", "head"):
                    if k in part and (not isinstance(part[k], (int, float)) or abs(part[k]) > 90):
                        errs.append(f"pose {name}: {k} must be degrees within +-90")
                for jn, jv in (part.get("joints") or {}).items():
                    if jn not in ((sk or {}).get("joints") or {}):
                        errs.append(f"pose {name}: joint {jn} not in skeleton.joints")
                    elif not isinstance(jv, (int, float)):
                        allowed = set(JOINT_CHANNELS) | {"jaw_deg"}  # SPX-07a alias
                        if not (isinstance(jv, dict) and set(jv) <= allowed):
                            errs.append(f"pose {name}: joint {jn} must be degrees or {{{', '.join(sorted(allowed))}}}")
                if part.get("ik") is not None and not isinstance(part.get("ik"), dict):
                    errs.append(f"pose {name}: ik must be an object of chain targets")
                hs = part.get("head_scale")
                if hs is not None and not (isinstance(hs, list) and len(hs) == 2 and all(isinstance(x, (int, float)) and 0.5 <= x <= 1.6 for x in hs)):
                    errs.append(f"pose {name}: head_scale must be [sx, sy] factors in [0.5, 1.6]")
    elif not isinstance(poses, list):
        errs.append("poses must be a list or an object")
    # (0.4) wardrobe / drawing changes / clips / anchors
    angles = set(rig.get("angles") or {})
    for name, o in (rig.get("outfits") or {}).items():
        if not isinstance(o, dict) or not isinstance(o.get("views"), dict):
            errs.append(f"outfit {name} needs views{{angle: ...}}")
            continue
        for ang, vs in o["views"].items():
            if angles and ang not in angles:
                errs.append(f"outfit {name}: unknown view {ang}")
            for lay in (vs or {}).get("add") or []:
                if not isinstance(lay, dict) or not lay.get("name") or not lay.get("art"):
                    errs.append(f"outfit {name}/{ang}: add layers need name and art")
                elif lay.get("pivot") is not None and not (
                        isinstance(lay.get("pivot"), (list, tuple)) and len(lay["pivot"]) == 2):
                    errs.append(f"outfit {name}/{ang}: pivot must be [x, y]")
            for part, table in ((vs or {}).get("variants") or {}).items():
                if not isinstance(table, dict):
                    errs.append(f"outfit {name}/{ang}: variants.{part} must be an object")
                    continue
                for variant, rel in table.items():
                    if rel is None or not isinstance(rel, str):
                        errs.append(f"outfit {name}/{ang}: variants.{part}.{variant} must be a path string or \"\"")
    names = set(pose_names(rig))
    for name, cl in (rig.get("clips") or {}).items():
        keys = (cl or {}).get("keys")
        if not keys:
            errs.append(f"clip {name} has no keys")
            continue
        errs += [f"clip {name}: {e}" for e in validate_keys(keys, names)]
        if (cl or {}).get("end") not in (None, "rest", "hold"):
            errs.append(f"clip {name}: end must be rest or hold")
    parts = rig.get("parts") or {}
    for cname, cyc in (rig.get("cycles") or {}).items():
        for v in (cyc or {}).get("variants", []):
            if v not in parts.get((cyc or {}).get("part", "legs"), {}):
                errs.append(f"cycle {cname}: variant {v} not in parts.{(cyc or {}).get('part', 'legs')}")
    def _outfit_defines_variant(part: str, variant: str) -> bool:
        for o in (rig.get("outfits") or {}).values():
            for vs in (o.get("views") or {}).values():
                table = ((vs or {}).get("variants") or {}).get(part) or {}
                if variant in table:
                    return True
        return False

    if isinstance(poses, dict):
        for name, spec in poses.items():
            for part, v in ((spec or {}).get("parts") or {}).items():
                if v == "":
                    continue  # hide
                if v not in parts.get(part, {}) and not _outfit_defines_variant(part, v):
                    errs.append(f"pose {name}: part variant {part}/{v} not in rig parts")
    for an, spec in (rig.get("anchors") or {}).items():
        if not isinstance((spec or {}).get("at"), dict):
            errs.append(f"anchor {an} needs at{{angle: [x, y]}}")
    return errs


def validate_keys(keys: list, pose_names_: set) -> list[str]:
    """(0.6) key-pose contract: {pose, frames, kind?, tween?, ease?, via?, moving_hold?}."""
    from .specs import EASINGS, KEY_KINDS
    errs = []
    for i, k in enumerate(keys or []):
        if not isinstance(k, dict):
            errs.append(f"key {i} must be an object")
            continue
        for f in sorted(set(k) - KEY_FIELDS):
            errs.append(f"key {i}: unknown field {f} (allowed: {', '.join(sorted(KEY_FIELDS))})")
        if k.get("pose") not in pose_names_:
            errs.append(f"pose {k.get('pose')} not in rig poses")
        if not isinstance(k.get("frames", 4), int) or k.get("frames", 4) < 1:
            errs.append("frames must be a positive integer")
        if k.get("kind") is not None and k["kind"] not in KEY_KINDS:
            errs.append(f"key {i}: kind must be one of {', '.join(KEY_KINDS)}")
        if k.get("ease") is not None and k["ease"] not in EASINGS:
            errs.append(f"key {i}: ease must be one of {', '.join(EASINGS)}")
        t = k.get("tween")
        if t is not None and (not isinstance(t, int) or t < 0 or t > k.get("frames", 4)):
            errs.append(f"key {i}: tween must be an integer in [0, frames]")
        v = k.get("via")
        if v is not None and not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)):
            errs.append(f"key {i}: via must be [dx, dy]")
        mh = k.get("moving_hold")
        if mh is not None and (not isinstance(mh, dict) or set(mh) - {"torso", "head", "root"}):
            errs.append(f"key {i}: moving_hold may set torso, head (degrees) and root [dx, dy]")
    return errs


def validate_attachments(rig: dict, base_roots: dict) -> list[str]:
    """base_roots: angle -> parsed base SVG root. Checks parts/paths exist and explicit anchors lie on their part."""
    errs = []
    for name, att in (rig.get("attachments") or {}).items():
        for angle, vs in (att.get("views") or {}).items():
            if vs.get("hidden"):
                continue
            root = base_roots.get(angle)
            if root is None:
                errs.append(f"attachment {name}: unknown view {angle}")
                continue
            ids = {e.get("id"): e for e in root.iter() if e.get("id")}
            part = vs.get("anchor", {}).get("part", vs.get("parent", "head"))
            if vs.get("parent", "head") not in ids or part not in ids:
                errs.append(f"attachment {name}/{angle}: parent/anchor part missing in base art")
                continue
            p = anchor_point(ids[part], vs["anchor"])
            if p is None:
                errs.append(f"attachment {name}/{angle}: anchor path {vs['anchor'].get('path', 0)} missing in part {part}")
                continue
            pts = [q for pth in ids[part].iter(tag("path")) for q in path_points(pth.get("d"))]
            if pts and vs["anchor"].get("at"):
                x0, x1 = min(x for x, _ in pts) - 6, max(x for x, _ in pts) + 6
                y0, y1 = min(y for _, y in pts) - 6, max(y for _, y in pts) + 6
                if not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
                    errs.append(f"attachment {name}/{angle}: anchor {p} is off its part {part}")
    return errs
