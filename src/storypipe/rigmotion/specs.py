"""Procedural body motion envelopes, easings, pose blending, and IK helpers."""
from __future__ import annotations

import copy


MOTIONS = {
    "lean_in": "upper body leans toward the facing direction (front view: grows toward camera)",
    "lean_back": "upper body leans away from the facing direction",
    "recoil": "fast backwards jolt with decay",
    "shake": "rage shake, horizontal oscillation of the whole body",
    "tremble": "small nervous jitter",
    "bounce": "hops in place (two small bounces)",
    "jump": "single jump over the event window",
    "nod": "one head nod",
    "head_tilt": "head tilts and holds",
    "laugh": "shoulders bob, head back",
    "puff_up": "chest out, grows slightly (shout prep)",
    "slump": "sags down, head drops",
    # (0.4)
    "walk": "walks in the facing direction over the event window (intensity = distance factor); front view walks toward camera; leg drawing cycle from rig 'cycles.walk'",
    "weight_shift": "shifts weight onto one hip and holds (hip sway, counter-tilt of the torso)",
    "anticipate": "small opposite wind-up (crouch, lean back) before an action",
    "squash": "squash (wider, shorter) with ease in/out",
    "stretch": "stretch (narrower, taller) with ease in/out",
    "smear": "two-frame smear: strong stretch along the facing direction on the first frames, then settles",
}
EASINGS = ["linear", "overshoot", "ease_in", "ease_out", "ease_in_out"]
KEY_KINDS = ["key", "start", "anticipation", "breakdown", "switch", "impact", "recovery", "hold", "end", "smear"]


def has_skeleton(rig: dict) -> bool:
    return isinstance(rig.get("skeleton"), dict)


def pose_names(rig: dict) -> list[str]:
    p = rig.get("poses", ["neutral"])
    names = list(p.keys()) if isinstance(p, dict) else list(p)
    return names if "neutral" in names else ["neutral"] + names


def pose_spec(rig: dict, name: str | None, angle: str) -> dict:
    p = rig.get("poses")
    if not isinstance(p, dict) or not name:
        return {}
    spec = copy.deepcopy(p.get(name) or {})
    ov = (spec.pop("angles", None) or {}).get(angle) or {}
    for k, v in ov.items():
        if isinstance(v, dict) and isinstance(spec.get(k), dict):
            spec[k] = {**spec[k], **{kk: ({**spec[k].get(kk, {}), **vv} if isinstance(vv, dict) else vv) for kk, vv in v.items()}}
        else:
            spec[k] = v
    ik = spec.pop("ik", None)
    chains_src = (rig.get("skeleton") or {}).get("ik_chains") or {}
    if ik and chains_src:
        spec = resolve_ik(rig, angle, spec, ik)
    elif ik and (rig.get("painted_ik_chains") or rig.get("painted_parts")):
        spec["ik"] = ik
    # Normalize jaw_deg → rot so downstream always sees joint channels
    if spec.get("joints"):
        spec["joints"] = {n: joint_values(v) for n, v in spec["joints"].items()}
    return spec


def _view_value(value, angle: str):
    """Resolve a chain field for one view.

    Numbers and length pairs pass through. A dict is a view map and is never borrowed from
    another view: a missing angle (and no ``*``) is an error, not a fallback.
    """
    if isinstance(value, dict):
        if angle in value:
            return value[angle], False
        if "*" in value:
            return value["*"], False
        return None, True
    return value, False


def resolve_ik(rig: dict, angle: str, spec: dict, ik: dict | None = None) -> dict:
    """(0.8.1) Re-solve IK targets into joint/limb angles for this view. Call per animation state when a contact
    lock must stay on a moving world target — do not only lerp previously solved angles.

    Lengths, rest angles and the root pivot may be scalars or ``{view: value}``. The current view is
    resolved before ``apply_ik_to_pose``. A missing chain, a missing target, or a view without its own
    lengths/rest/pivot is recorded on ``ik_report`` and is not solved with another view's bones.
    """
    from ..ik import apply_ik_to_pose
    targets = ik if ik is not None else (spec.get("ik") or {})
    chains_src = (rig.get("skeleton") or {}).get("ik_chains") or {}
    if not targets:
        return spec
    if not chains_src:
        out = dict(spec)
        out["ik"] = {k: dict(v) if isinstance(v, dict) else v for k, v in targets.items()}
        out["ik_report"] = [{"chain": cn, "error": "unknown ik chain"} for cn in targets]
        return out
    chains, resolved = {}, {}
    for cn, tgt in targets.items():
        raw = chains_src.get(cn) or {}
        ch = dict(raw)
        t = dict(tgt) if isinstance(tgt, dict) else {}
        if not raw:
            chains[cn], resolved[cn] = {}, t
            continue
        missing = []
        for key in ("root_pivot", "lengths", "rest1_deg", "rest2_deg"):
            if key not in ch:
                continue
            val, absent = _view_value(ch[key], angle)
            if absent:
                missing.append(key)
            else:
                ch[key] = val
        errs = []
        if missing:
            errs.append(f"missing {', '.join(missing)} for view {angle}")
        if "target" not in t:
            errs.append("missing target")
        if errs:
            ch["_error"] = "; ".join(errs)
        elif "root" not in t and ch.get("root_pivot") is not None:
            t["root"] = ch["root_pivot"]
        chains[cn], resolved[cn] = ch, t
    out, _ = apply_ik_to_pose(spec, chains, resolved)
    return out


def _lerp(a, b, w):
    return a + (b - a) * w



JOINT_CHANNELS = {"rot": 0.0, "sx": 1.0, "sy": 1.0, "dx": 0.0, "dy": 0.0}


def joint_values(v) -> dict:
    """(0.6) pose joint value: degrees, or {rot, sx, sy, dx, dy} (missing channels at rest).
    (0.8.1 / SPX-07a) jaw_deg is an alias for rot on jaw joints (Unterkiefer channel)."""
    if isinstance(v, (int, float)):
        return {**JOINT_CHANNELS, "rot": float(v)}
    raw = dict(v or {})
    if "jaw_deg" in raw and "rot" not in raw:
        raw["rot"] = raw["jaw_deg"]
    return {k: float(raw.get(k, d)) for k, d in JOINT_CHANNELS.items()}


def select_bend_parts(rig: dict, angle: str, joints: dict) -> dict:
    """(0.8.1 / SPX-17) pick part drawing variants from joint rotation (bend / foreshorten tables).

    skeleton.joints.<name>.drawings = [{min_deg, max_deg, variant}] or a view map {view: [...]}.
    Also accepts skeleton.bend_drawings {part: [{min_deg, max_deg, variant, joint}]}.
    Returns {part: variant} to merge into pose parts (exact swap; no scaling substitute).
    """
    out = {}
    sk = rig.get("skeleton") or {}
    for jn, jd in (sk.get("joints") or {}).items():
        table = jd.get("drawings")
        if isinstance(table, dict):
            table = table.get(angle) or table.get("*")
        if not table:
            continue
        deg = joint_values((joints or {}).get(jn, 0))["rot"]
        for row in table:
            if float(row["min_deg"]) <= deg <= float(row["max_deg"]):
                out[jd.get("part", jn)] = row["variant"]
                break
    for part, rows in (sk.get("bend_drawings") or {}).items():
        table = rows.get(angle) if isinstance(rows, dict) and not isinstance(rows, list) and "min_deg" not in rows else rows
        if isinstance(table, dict):
            table = table.get(angle) or table.get("*")
        if not table:
            continue
        for row in table:
            jn = row.get("joint")
            deg = joint_values((joints or {}).get(jn, 0))["rot"] if jn else 0.0
            if float(row["min_deg"]) <= deg <= float(row["max_deg"]):
                out[part] = row["variant"]
                break
    return out


def blend(a: dict, b: dict, w: float, swap_at_key: bool = False, via=None) -> dict:
    """Interpolate two pose specs (numbers lerp; hands/front/parts switch at w>=0.5).
    (0.6) swap_at_key: drawings (hands, front order, part variants) switch on the first frame of the transition, never
    on a half tween weight. via: [dx, dy] control offset of the root path (quadratic arc instead of a straight line)."""
    if w == 1.0 and not via:
        return b
    if w <= 0.0:
        return a
    out = {}
    for k in ("torso", "head"):
        out[k] = _lerp(float(a.get(k, 0)), float(b.get(k, 0)), w)
    ra, rb = a.get("root", [0, 0]), b.get("root", [0, 0])
    if via:  # spatial path: quadratic Bezier through the midpoint offset; timing stays the caller's eased w
        cx, cy = (ra[0] + rb[0]) / 2 + float(via[0]), (ra[1] + rb[1]) / 2 + float(via[1])
        u = 1 - w
        out["root"] = [u * u * ra[0] + 2 * u * w * cx + w * w * rb[0], u * u * ra[1] + 2 * u * w * cy + w * w * rb[1]]
    else:
        out["root"] = [_lerp(ra[0], rb[0], w), _lerp(ra[1], rb[1], w)]
    limbs = {}
    for lid in set(a.get("limbs", {})) | set(b.get("limbs", {})):
        la, lb = a.get("limbs", {}).get(lid, {}), b.get("limbs", {}).get(lid, {})
        limbs[lid] = {j: _lerp(float(la.get(j, 0)), float(lb.get(j, 0)), w) for j in ("shoulder", "elbow")}
        from .pose import LIMB_SCALES
        for j in LIMB_SCALES:  # (0.5) foreshortening factors lerp from 1.0
            if j in la or j in lb:
                limbs[lid][j] = _lerp(float(la.get(j, 1.0)), float(lb.get(j, 1.0)), w)
    out["limbs"] = limbs
    ja, jb = a.get("joints") or {}, b.get("joints") or {}
    if ja or jb:  # (0.6) rig 2.0 joints lerp channel-wise from rest
        out["joints"] = {}
        for n in sorted(set(ja) | set(jb)):
            va, vb = joint_values(ja.get(n, 0)), joint_values(jb.get(n, 0))
            out["joints"][n] = {k: _lerp(va[k], vb[k], w) for k in JOINT_CHANNELS}
    if "head_scale" in a or "head_scale" in b:  # (0.6) local head squash / stretch about the neck
        ha, hb = a.get("head_scale", [1, 1]), b.get("head_scale", [1, 1])
        out["head_scale"] = [_lerp(float(ha[0]), float(hb[0]), w), _lerp(float(ha[1]), float(hb[1]), w)]
    src = b if (w > 0 if swap_at_key else w >= 0.5) else a
    out["hands"], out["front"] = src.get("hands", {}), src.get("front", [])
    if src.get("parts"):
        out["parts"] = src["parts"]
    # (0.8.1) IK contact stability: lerp targets and keep them; caller re-solves via resolve_ik / pose_spec.
    ia, ib = a.get("ik") or {}, b.get("ik") or {}
    if ia or ib:
        ik = {}
        for cn in set(ia) | set(ib):
            ta, tb = ia.get(cn) or {}, ib.get(cn) or {}
            if "target" in ta or "target" in tb:
                pa, pb = ta.get("target") or tb.get("target"), tb.get("target") or ta.get("target")
                tgt = [_lerp(float(pa[0]), float(pb[0]), w), _lerp(float(pa[1]), float(pb[1]), w)]
                entry = {**ta, **{k: v for k, v in tb.items() if k != "target"}, "target": tgt}
                if "blend" in ta or "blend" in tb:
                    entry["blend"] = _lerp(float(ta.get("blend", 1.0)), float(tb.get("blend", 1.0)), w)
                ik[cn] = entry
            else:
                ik[cn] = tb or ta
        out["ik"] = ik
    return out
