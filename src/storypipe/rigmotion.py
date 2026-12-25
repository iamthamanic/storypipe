"""Part-rig posing and procedural body motion (v0.3).

Rigs opt in with data only (library manifest): a named-group SVG base per angle (torso, head, arms as polylines,
hands as groups) plus a rig-level "skeleton" and a "poses" dict of joint deltas. Nothing here knows any
character: everything is driven by manifest data and the resolved frame state. Rigs without a skeleton render
exactly as before (v0.2 behaviour).

Coordinates: all deltas are applied in the angle's *local* art coordinates (inside a mirror wrapper such as
"translate(300 0) scale(-1 1)" when the angle is a mirrored copy), so one pose spec works for mirrored angles.
SVG convention: +deg rotates clockwise on screen, y grows downwards.
"""
from __future__ import annotations

import copy
import math
import re
import xml.etree.ElementTree as ET

from .svgsafe import tag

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
LIMB_RE = re.compile(r"^\s*M\s*(-?[\d.]+)[ ,]+(-?[\d.]+)((?:\s*L\s*-?[\d.]+[ ,]+-?[\d.]+)+)\s*$")
PT_RE = re.compile(r"L\s*(-?[\d.]+)[ ,]+(-?[\d.]+)")

# ---------------------------------------------------------------- affine helpers (SVG matrix a b c d e f)
I = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m1, m2):
    """m1 . m2 (apply m2 first)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def T(dx, dy):
    return (1.0, 0.0, 0.0, 1.0, float(dx), float(dy))


def R(deg, cx=0.0, cy=0.0):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return mul(T(cx, cy), mul((c, s, -s, c, 0.0, 0.0), T(-cx, -cy)))


def S(sx, sy, cx=0.0, cy=0.0):
    return mul(T(cx, cy), mul((float(sx), 0.0, 0.0, float(sy), 0.0, 0.0), T(-cx, -cy)))


def apply(m, x, y):
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def svg(m) -> str:
    return "matrix(" + " ".join(f"{v:.5f}" for v in m) + ")"


def is_identity(m, eps=1e-6):
    return all(abs(x - y) < eps for x, y in zip(m, I))


def parse_transform(s: str | None):
    m = I
    for fn, args in re.findall(r"(\w+)\s*\(([^)]*)\)", s or ""):
        v = [float(x) for x in re.split(r"[ ,]+", args.strip()) if x]
        if fn == "translate":
            t = T(v[0], v[1] if len(v) > 1 else 0)
        elif fn == "scale":
            t = S(v[0], v[1] if len(v) > 1 else v[0])
        elif fn == "rotate":
            t = R(v[0], *(v[1:3] if len(v) >= 3 else (0, 0)))
        elif fn == "matrix":
            t = tuple(v)
        else:
            continue
        m = mul(m, t)
    return m


def file_wrapper(root: ET.Element):
    """Mirror/placement wrapper of an angle file: a single top-level <g transform> without id -> its matrix."""
    kids = list(root)
    if len(kids) == 1 and kids[0].tag == tag("g") and kids[0].get("transform") and not kids[0].get("id"):
        return parse_transform(kids[0].get("transform"))
    return I


def conj(W, D):
    """Express a local-coordinate delta D in file coordinates: W . D . W^-1."""
    return mul(W, mul(D, inv(W)))


# ---------------------------------------------------------------- pose specs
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
    from .ik import apply_ik_to_pose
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


# ---------------------------------------------------------------- procedural motion
def _env(t, dur, attack=3, release=3):
    if dur <= 0:
        return 0.0
    up = min(1.0, (t + 1) / max(1, attack))
    down = min(1.0, max(0.0, (dur - t) / max(1, release)))
    x = min(up, down)
    return x * x * (3 - 2 * x)


def motion(events: list[dict], facing: int, talk: float = 0.0, talk_cfg: dict | None = None, walk_cfg: dict | None = None) -> dict:
    """events: [{value, t, dur, intensity}] active body motions; returns local deltas.
    (0.7) walk_cfg = rig cycles.walk: phase_frames (default 3) and, with travel 'stepped' + stride_px, the body advances one
    stride per drawing phase (on the contact), so a planted foot does not slide; default = legacy continuous travel."""
    wc = walk_cfg or {}
    phase = max(1, int(wc.get("phase_frames", 3)))
    stepped = wc.get("travel") == "stepped" and wc.get("stride_px")
    dx = dy = torso = head = 0.0
    sc = sx = sy = 1.0
    walk_phase = None
    f = facing
    for e in events:
        v, t, dur, k = e["value"], e["t"], max(1, e["dur"]), float(e.get("intensity", 1.0))
        en = _env(t, dur)
        if v == "lean_in":
            if f:
                torso += f * 7 * en * k; head += f * 3 * en * k; dx += f * 6 * en * k
            else:
                sc *= 1 + 0.05 * en * k; head += 4 * en * k
        elif v == "lean_back":
            if f:
                torso -= f * 7 * en * k; head -= f * 5 * en * k; dx -= f * 8 * en * k
            else:
                sc *= 1 - 0.04 * en * k; head -= 4 * en * k; dy -= 4 * en * k
        elif v == "recoil":
            a = math.exp(-t / 4.0) * min(1.0, (t + 1) / 2)
            ff = f or -1
            torso -= ff * 12 * a * k; head -= ff * 9 * a * k; dx -= ff * 18 * a * k
        elif v == "shake":
            dx += 6 * k * math.sin(t * math.pi / 1.5) * en; head += 3 * k * math.sin(t * math.pi / 1.5 + 1) * en
        elif v == "tremble":
            dx += 1.6 * k * math.sin(t * 2.3) * en; dy += 1.0 * k * math.sin(t * 3.7) * en
        elif v == "bounce":
            dy -= 12 * k * abs(math.sin(math.pi * t / 5)) * (1 if t < 10 else 0)
        elif v == "jump":
            dy -= 70 * k * max(0.0, math.sin(math.pi * min(t, dur) / dur))
        elif v == "nod":
            head += 9 * k * (math.sin(math.pi * t / 6) if t < 6 else 0) * (f or 1) * (1 if f else 1)
        elif v == "head_tilt":
            head += (f or 1) * 9 * k * en
        elif v == "laugh":
            torso += 2.5 * k * math.sin(t * math.pi / 2) * en; head -= (f or 1) * 6 * k * en; dy -= 3 * k * abs(math.sin(t * math.pi / 2)) * en
        elif v == "puff_up":
            sc *= 1 + 0.06 * en * k; torso -= (f or 0) * 3 * en * k; dy -= 4 * en * k
        elif v == "slump":
            dy += 6 * en * k; torso += (f or 0) * 5 * en * k; head += (f or 1) * 10 * en * k; sc *= 1 - 0.02 * en * k
        elif v == "walk" and stepped:  # (0.7) stride-locked travel: whole strides per drawing phase
            steps = ((dur - 1) if e.get("done") else t) // phase  # arrival = the last walking frame (no extra step at the end)
            if f:
                dx += f * float(wc["stride_px"]) * k * steps
            else:
                sc *= 1 + 0.012 * k * steps
            if not e.get("done"):
                if wc.get("phase_mode") == "distance":
                    from .cel.walk_phase import walk_phase_from_distance

                    n_var = max(1, int(wc.get("cycle_variants", 2)))
                    dist = abs(f * float(wc["stride_px"]) * k * steps) if f else 0.0
                    walk_phase = walk_phase_from_distance(
                        dist, stride_px=float(wc["stride_px"]), variants=n_var
                    )
                else:
                    walk_phase = t // phase  # index into all cycle variants (apply_pose wraps it)
        elif v == "walk" and e.get("done"):  # (0.4) finished walk: stay at the arrival point, standing
            if f:
                dx += f * 90 * k
            else:
                sc *= 1 + 0.12 * k
        elif v == "walk":  # (0.4)
            prog = min(1.0, t / dur)
            if f:
                dx += f * 90 * k * prog
            else:
                sc *= 1 + 0.12 * k * prog
            dy -= 3.0 * abs(math.sin(math.pi * t / 3.0))
            torso += (f or 0) * 2.5
            walk_phase = (t // phase) % 2
        elif v == "weight_shift":
            dx += (f or 1) * 5 * en * k; torso -= (f or 1) * 3 * en * k; head += (f or 1) * 2 * en * k
        elif v == "anticipate":
            dy += 6 * en * k; sy *= 1 - 0.05 * en * k; sx *= 1 + 0.03 * en * k; torso -= (f or 0) * 4 * en * k; head -= (f or 0) * 3 * en * k
        elif v == "squash":
            sy *= 1 - 0.12 * en * k; sx *= 1 + 0.08 * en * k
        elif v == "stretch":
            sy *= 1 + 0.10 * en * k; sx *= 1 - 0.06 * en * k
        elif v == "smear":
            a = 1.0 if t < 2 else max(0.0, 1 - (t - 1) / 3.0)
            sx *= 1 + 0.30 * k * a; sy *= 1 - 0.08 * k * a; dx += (f or 1) * 14 * k * a; torso += (f or 0) * 6 * k * a
    if talk and talk_cfg:
        head += float(talk_cfg.get("head_deg", 0)) * talk * (f or 1)
        dy -= float(talk_cfg.get("bob_px", 0)) * talk
    out = {"dx": dx, "dy": dy, "torso": torso, "head": head, "scale": sc}
    if sx != 1.0 or sy != 1.0:
        out["sx"], out["sy"] = sx, sy
    if walk_phase is not None:
        out["walk_phase"] = int(walk_phase)
    return out


def ease(u: float, kind: str = "linear") -> float:
    """(0.4) pose tween easing; 'overshoot' passes the target (w > 1) and settles (snap with overshoot)."""
    u = max(0.0, min(1.0, u))
    if kind == "overshoot":
        c1 = 1.70158
        c3 = c1 + 1
        return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2
    if kind == "ease_in":  # (0.6) slow out of the previous key, fast into this one
        return u * u
    if kind == "ease_out":
        return 1 - (1 - u) * (1 - u)
    if kind == "ease_in_out":
        return u * u * (3 - 2 * u)
    return u


def motion_matrix(mot: dict, gx: float, gy: float):
    """root-space matrix of a motion result (translation, uniform + squash/stretch scale about the ground point)."""
    s = mot.get("scale", 1.0)
    return mul(T(mot["dx"], mot["dy"]), S(s * mot.get("sx", 1.0), s * mot.get("sy", 1.0), gx, gy))


# ---------------------------------------------------------------- applying to an appended base
def _parents(root):
    return {c: p for p in root.iter() for c in p}


def _wrap(el, parents, m):
    if is_identity(m):
        return el
    p = parents[el]
    i = list(p).index(el)
    g = ET.Element(tag("g"), {"transform": svg(m)})
    p.remove(el)
    g.append(el)
    p.insert(i, g)
    parents[el], parents[g] = g, p
    return g


LIMB_SCALES = ("upper", "reach", "hand_scale")  # (0.5) per-limb foreshortening: upper-arm / forearm length, hand size


def _rewrite_limb(el, shoulder, elbow, upper=1.0, reach=1.0):
    """Rotate a 3-point polyline limb at its first (shoulder) and middle (elbow) joints. Returns (old_wrist, new_wrist, angle).
    (0.5) upper / reach scale the upper-arm / forearm segment (a limb pointing at or away from the camera is foreshortened)."""
    res = None
    for p in el.iter(tag("path")):
        m = LIMB_RE.match(p.get("d", ""))
        if not m:
            continue
        pts = [(float(m.group(1)), float(m.group(2)))] + [(float(x), float(y)) for x, y in PT_RE.findall(m.group(3))]
        if len(pts) < 2:
            continue
        Sx, Sy = pts[0]
        rs = R(shoulder, Sx, Sy)
        e2 = apply(rs, *pts[1])
        e2 = (Sx + (e2[0] - Sx) * upper, Sy + (e2[1] - Sy) * upper)
        new = [pts[0], e2]
        if len(pts) >= 3:
            ex, ey = pts[1]
            w = apply(R(shoulder + elbow, ex, ey), *pts[2])
            new.append(((w[0] - ex) * reach + e2[0], (w[1] - ey) * reach + e2[1]))
            new += pts[3:]
        p.set("d", "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in new))
        res = (pts[-1], new[-1], shoulder + (elbow if len(pts) >= 3 else 0))
    return res


def swap_part(el: ET.Element, art) -> None:
    """(0.4) drawing change: replace the contents of a named part (keeps the part element, its id and transform)."""
    for c in list(el):
        el.remove(c)
    for c in art:
        el.append(copy.deepcopy(c))


def _tag_hand_over_ids(el: ET.Element, prefix: str, hid: str) -> None:
    """Rename bare glyph id 'over' to '<prefix>_<hid>_over' so compose.lift_hand_over can raise fingers above props."""
    for d in el.iter():
        if d.get("id") == "over":
            d.set("id", f"{prefix}_{hid}_over")


def apply_pose(g: ET.Element, prefix: str, rig: dict, angle: str, spec: dict, mot: dict, hand_override: dict,
               hand_glyph, part_art=None) -> dict:
    """Mutate the appended base parts in g (ids prefixed with prefix_). Returns {"root": M, "head": M, "W": W}
    local-coordinate matrices for the actor root and for head-attached overlays (eyes/mouth)."""
    sk = rig["skeleton"]
    al = (sk.get("aliases") or {}).get(angle, {})
    pid = lambda name: f"{prefix}_{al.get(name, name)}"
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    wrapped = {}

    def wrap(el, m):
        wrapped[el] = m
        return _wrap(el, parents, m)
    hip = sk.get("hip", [150, 290])
    neck = sk.get("neck", [150, 170])
    gx, gy = rig.get("ground", [150, 434])
    root_xy = spec.get("root", [0, 0])
    root = mul(T(root_xy[0], root_xy[1]), motion_matrix(mot, gx, gy))
    # (0.4) drawing changes: pose 'parts' {part: variant} and the walk cycle (rig 'cycles.walk': {part, variants[]})
    # (0.8.1 / SPX-17) bend/foreshorten tables override by joint angle after authored parts
    swaps = dict(spec.get("parts") or {})
    swaps.update(select_bend_parts(rig, angle, spec.get("joints") or {}))
    cyc = (rig.get("cycles") or {}).get("walk")
    if cyc and mot.get("walk_phase") is not None and cyc.get("variants"):  # phase index into the variants (2-phase default)
        swaps[cyc.get("part", "legs")] = cyc["variants"][mot["walk_phase"] % len(cyc["variants"])]
    swapped = {}
    if swaps and part_art is not None:
        for part, variant in sorted(swaps.items()):
            el = by_id.get(pid(part))
            if el is None:
                continue
            if variant == "":  # outfit / pose may hide a part (empty variant string)
                par = parents.get(el)
                if par is not None:
                    par.remove(el)
                    swapped[part] = ""
                continue
            art = part_art(part, variant)
            if art is not None:
                swap_part(el, art)
                swapped[part] = variant
                # Joint-rig hand drawings carry bare id="over"; tag for lift_hand_over (both hands).
                if part in ("hand_r", "right_hand", "r_hand"):
                    _tag_hand_over_ids(el, prefix, "hand_r")
                elif part in ("hand_l", "left_hand", "l_hand"):
                    _tag_hand_over_ids(el, prefix, "hand_l")
    neck = (sk.get("necks") or {}).get(angle, neck)
    upper = R(float(spec.get("torso", 0)) + mot["torso"], hip[0], hip[1])
    head = mul(upper, R(float(spec.get("head", 0)) + mot["head"], neck[0], neck[1]))
    hs = spec.get("head_scale")
    if hs and (hs[0] != 1 or hs[1] != 1):  # (0.6) local head squash / stretch about the neck (eyes and mouth ride along)
        head = mul(head, S(float(hs[0]), float(hs[1]), neck[0], neck[1]))
    limbs = sk.get("limbs", {})
    hands_done = set()
    hand_m, wrists, shapes = {}, {}, {}
    for lid, ld in limbs.items():
        el = by_id.get(pid(lid))
        if el is None:
            continue
        js = (spec.get("limbs") or {}).get(lid, {})
        res = _rewrite_limb(el, float(js.get("shoulder", 0)), float(js.get("elbow", 0)),
                            float(js.get("upper", 1.0)), float(js.get("reach", 1.0))) if js else None
        hose_cfg = ld.get("cel_sleeve_hose")
        if hose_cfg is False:
            hose_cfg = None
        elif hose_cfg is True:
            hose_cfg = dict((rig.get("cel") or {}).get("sleeve_hose_defaults") or {})
        elif hose_cfg:
            hose_cfg = dict(hose_cfg)
        if hose_cfg is not None:
            from .cel.sleeve_hose import paint_sleeve_hose_limb

            paint_sleeve_hose_limb(el, hose_cfg)
        wrap(el, upper)
        hid = ld.get("hand")
        hel = by_id.get(pid(hid)) if hid else None
        if hel is None:
            continue
        hands_done.add(hid)
        hm = upper
        if res:
            (ox, oy), (nx, ny), ang = res
            hm = mul(upper, mul(T(nx - ox, ny - oy), R(ang, ox, oy)))
            k = float(js.get("hand_scale", 1.0))
            if k != 1.0:  # (0.5) hand nearer to / farther from the camera
                hm = mul(hm, S(k, k, ox, oy))
            wrists[hid] = (ox, oy)
        else:
            wrists[hid] = _wrist_of(el)
        hand_m[hid] = hm
        shape = (hand_override or {}).get(hid) or (spec.get("hands") or {}).get(hid)
        if shape:
            shapes[hid] = shape
        if shape and hand_glyph is not None:
            inner = next((c for c in hel if c.tag == tag("g")), None)
            src = hand_glyph(shape)
            if inner is not None and src is not None:
                for c in list(inner):
                    inner.remove(c)
                tgt = inner
                if hid in (sk.get("hand_mirror") or []):
                    tgt = ET.SubElement(inner, tag("g"), {"transform": "scale(-1 1)"})
                for c in src:
                    cc = copy.deepcopy(c)
                    for d in cc.iter():  # (0.5) hand over-layer: finger art drawn in front of a held prop
                        if d.get("id") == "over":
                            d.set("id", f"{prefix}_{hid}_over")
                    tgt.append(cc)
        wrap(hel, hm)
    for part in sk.get("upper_body", ["torso", "neck"]):
        el = by_id.get(pid(part))
        if el is not None and part not in limbs and part not in hands_done and part != sk.get("head", "head"):
            wrap(el, upper)
    hel = by_id.get(pid(sk.get("head", "head")))
    if hel is not None:
        wrap(hel, head)
    joint_m = _apply_joints(sk, angle, spec, by_id, pid, parents, wrapped, {"root": I, "upper": upper, "head": head, **hand_m})
    # Joint-hierarchy hands: expose wrist pivots + apply hand channel / pose hands via glyph or part, tag overs.
    for hid in ("hand_r", "hand_l", "right_hand", "left_hand"):
        shape = (hand_override or {}).get(hid) or (spec.get("hands") or {}).get(hid)
        if shape:
            shapes[hid] = shape
        jn = "hand_r" if hid in ("hand_r", "right_hand") else "hand_l" if hid in ("hand_l", "left_hand") else None
        if jn and jn in joint_m and joint_m[jn][1] is not None:
            wrists[hid] = joint_m[jn][1]
            hand_m.setdefault(hid, joint_m[jn][0])
        if not jn or jn in hands_done:
            continue
        hel = by_id.get(pid(jn))
        if hel is None:
            continue
        # Prefer explicit hand glyph when the channel names a registered shape; else keep part-variant art.
        if shape and hand_glyph is not None:
            src = hand_glyph(shape)
            if src is not None:
                swap_part(hel, src)
                swapped[jn] = shape
        _tag_hand_over_ids(hel, prefix, jn)
        hands_done.add(jn)
        shapes.setdefault(jn, shape)
        if hid != jn and shape:
            shapes[hid] = shape
    for part in spec.get("front", []):
        el = by_id.get(pid(part))
        if el is None:
            continue
        node = el
        while parents.get(node) is not None and parents[node].get("id") is None and parents[node] is not g and parents[node].get("transform", "").startswith("matrix("):
            node = parents[node]
        top = parents.get(node)
        if top is not None:
            top.remove(node)
            top.append(node)
    out = {"root": root, "head": head, "upper": upper, "hands": hand_m, "wrists": wrists, "swapped": swapped, "hand_shapes": shapes}
    if joint_m:
        out["joints"] = joint_m
    # Authoritative joint channels applied this frame (for frame_meta / E-7 evidence).
    if spec.get("joints"):
        out["joint_angles"] = {n: joint_values(v) for n, v in spec["joints"].items()}
    return out


def joint_order(joints: dict) -> list[str]:
    """(0.6) parents before children; raises ValueError on a cycle."""
    order, state = [], {}

    def visit(n):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            raise ValueError(f"joint cycle at {n}")
        state[n] = 1
        par = (joints.get(n) or {}).get("parent", "upper")
        if par in joints:
            visit(par)
        state[n] = 2
        order.append(n)
    for n in sorted(joints):
        visit(n)
    return order


def joint_pivot(jd: dict, angle: str):
    pv = jd.get("pivot")
    if isinstance(pv, dict):
        pv = pv.get(angle)
    return pv


def _apply_joints(sk, angle, spec, by_id, pid, parents, wrapped, base_m) -> dict:
    """(0.6) rig 2.0: named parts with pivots and a parent chain (root | upper | head | hand id | another joint).
    M_joint = M_parent . T(dx, dy) . R(rot, pivot) . S(sx, sy, pivot). A part nested inside an already transformed part only gets
    the relative matrix, so nothing is transformed twice. Joints without a pivot for this view follow their parent rigidly.
    Returns {joint: (matrix, pivot)} in local art coordinates."""
    joints = sk.get("joints") or {}
    if not joints:
        return {}
    vals = spec.get("joints") or {}
    out = {}
    for name in joint_order(joints):
        jd = joints[name]
        par = jd.get("parent", "upper")
        pm = out[par][0] if par in out else base_m.get(par, base_m["upper"])
        pv = joint_pivot(jd, angle)
        m = pm
        if pv is not None:
            v = joint_values(vals.get(name, 0))
            m = mul(pm, mul(T(v["dx"], v["dy"]), mul(R(v["rot"], pv[0], pv[1]), S(v["sx"], v["sy"], pv[0], pv[1]))))
        out[name] = (m, tuple(pv) if pv is not None else None)
        el = by_id.get(pid(jd.get("part", name)))
        if el is None:
            continue
        anc = I
        if el in wrapped:
            anc = wrapped[el]
        else:
            n = parents.get(el)
            while n is not None:
                if n in wrapped:
                    anc = wrapped[n]
                    break
                n = parents.get(n)
        rel = mul(inv(anc), m)
        if not is_identity(rel):
            _wrap(el, parents, rel)
        wrapped[el] = m
    return out


def _wrist_of(el):
    for p in el.iter(tag("path")):
        m = LIMB_RE.match(p.get("d", ""))
        if m:
            pts = PT_RE.findall(m.group(3))
            if pts:
                return float(pts[-1][0]), float(pts[-1][1])
    return None


def facing_of(rig: dict, angle: str, W) -> int:
    f = (rig.get("skeleton") or {}).get("facing", {}).get(angle)
    if f is None:
        f = -1 if angle.endswith("_left") else 1 if angle.endswith("_right") else 0
        if W[0] < 0:
            f = -f  # mirrored copy: local art faces the other way
    return int(f)



from .rig_attach import (
    _ARITY as _ARITY,
    NUM_RE as NUM_RE,
    TOKEN_RE as TOKEN_RE,
    anchor_point as anchor_point,
    apply_attachments as apply_attachments,
    apply_outfit as apply_outfit,
    path_points as path_points,
)
from .rig_validate import (
    KEY_FIELDS as KEY_FIELDS,
    POSE_KEYS as POSE_KEYS,
    validate_attachments as validate_attachments,
    validate_keys as validate_keys,
    validate_rig as validate_rig,
)


def outfit_part_variant(rig: dict, outfit: str | None, angle: str, part: str, variant: str):
    """(0.8.1 / SPX-21) outfit-specific part variant art path, or None to fall through to rig.parts.

    outfits.<id>.views.<view>.variants.<part>.<variant> = relative art path | \"\" (hide the part).
    When present, this wins over the shared rig parts.<part>.<variant> so sit/bend drawings match the
    selected wardrobe (Sakko / Rollkragen / Laborkittel) without a second outfit runtime.
    """
    if not outfit or not variant:
        return None
    vs = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(angle) or {}
    table = (vs.get("variants") or {}).get(part)
    if not isinstance(table, dict) or variant not in table:
        return None
    return table[variant]


def outfit_art_names(rig: dict, outfit: str, angle: str) -> list[str]:
    vs = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(angle) or {}
    names = sorted(vs.get("swap") or {}) + [l["name"] for l in vs.get("add") or []]
    for part, table in (vs.get("variants") or {}).items():
        if isinstance(table, dict):
            for variant, rel in table.items():
                if rel:  # empty string = hide; no asset to index
                    names.append(f"variant:{part}/{variant}")
    return names


# ---------------------------------------------------------------- (0.4) anchors (hands, face, ...) for props and gaze
def matrix_angle(m) -> float:
    return math.degrees(math.atan2(m[1], m[0]))


def _hand_joint_names(name: str) -> tuple[str | None, str | None]:
    """Map anchor / limb hand id → (wrist_joint, hand_part)."""
    aliases = {
        "right_hand": ("hand_r", "hand_r"), "left_hand": ("hand_l", "hand_l"),
        "hand_r": ("hand_r", "hand_r"), "hand_l": ("hand_l", "hand_l"),
        "r_hand": ("hand_r", "hand_r"), "l_hand": ("hand_l", "hand_l"),
    }
    return aliases.get(name, (None, None))


def grip_anchor_meta(rig: dict, shape: str | None) -> dict | None:
    """Metadata-only grip center/axis for a hand shape (no hardcoded geometry). From rig.grip_anchors_local
    or skeleton.grip_anchors_local. Missing shape → None (must not invent a lock PASS).

    Glyph names like grip_M_closed_front / grip_M_contact_front resolve to calibrated stems
    (contact→closed, approach/preshape→open); geometry stays in assets, only the lookup is aliased.
    """
    if not shape:
        return None
    tables = [rig.get("grip_anchors_local"), (rig.get("skeleton") or {}).get("grip_anchors_local"),
              (rig.get("hands_meta") or {}).get("grip_anchors_local")]
    stem = shape.rsplit("_", 1)[0] if shape.endswith(("_front", "_back")) else shape
    # grip_{S|M|L}_{phase} → closed/open calibration rows
    phase_alias = {"contact": "closed", "approach": "open", "preshape": "open", "closed": "closed", "open": "open"}
    candidates = [shape, stem]
    bits = stem.split("_")
    if len(bits) >= 3 and bits[0] == "grip":
        mapped = phase_alias.get(bits[2])
        if mapped:
            candidates.append(f"grip_{bits[1]}_{mapped}")
    for key in candidates:
        for table in tables:
            if isinstance(table, dict) and key in table:
                return table[key]
    return None


def _joint_matrix(joints: dict, part: str):
    """Return the posed joint matrix for part, or None if unknown / unpivoted."""
    if part not in joints:
        return None
    jm, pv = joints[part]
    if pv is None and jm is None:
        return None
    return jm


def anchor_local(rig: dict, angle: str, res: dict, name: str):
    """Local-art point + local matrix of an anchor after posing.

    Joint-hierarchy hands (hand_r / hand_l / right_hand / left_hand): the posed joint matrix transforms the
    authored rest point. Preference order for the local point:
      1. grip_anchors_local.grip_center offset from the wrist pivot (calibrated shape)
      2. anchors.<name>.at.<view> when authored (rest-space point on the hand / joint part)
      3. wrist pivot alone
    Legacy limb hands still use wrist + skeleton.grip_px. Other anchors from rig 'anchors'
    {name: {part, at: {angle: [x,y]}}} — ``part`` may be any skeleton.joints name; the joint matrix of
    that frame is applied (SPX-19). Returns (matrix, (x, y)) or None when the anchor cannot be
    transformed (missing joint / grip) — callers must not treat None as a grip-lock PASS.
    """
    an = (rig.get("anchors") or {}).get(name) or {}
    hands = res.get("hands") or {}
    joints = res.get("joints") or {}
    shapes = res.get("hand_shapes") or {}
    authored_at = (an.get("at") or {}).get(angle)
    jn, _part = _hand_joint_names(name)
    if jn and jn in joints:
        jm, pv = joints[jn]
        if pv is None:
            return None
        shape = shapes.get(name) or shapes.get(jn) or shapes.get(_part)
        meta = grip_anchor_meta(rig, shape)
        if shape and meta is None and (rig.get("grip_anchors_local") or (rig.get("skeleton") or {}).get("grip_anchors_local")):
            # Shape requested but no calibrated center → refuse (no silent grip_px stand-in).
            return None
        m = mul(res["root"], jm)
        if meta and meta.get("grip_center") is not None:
            gc = meta["grip_center"]
            return m, (float(pv[0]) + float(gc[0]), float(pv[1]) + float(gc[1]))
        if authored_at is not None:
            # Authored rest point rides the joint hierarchy (replaces static world-coord workarounds).
            return m, (float(authored_at[0]), float(authored_at[1]))
        return m, (float(pv[0]), float(pv[1]))
    if name in hands and authored_at is None:
        w = (res.get("wrists") or {}).get(name)
        if w is None:
            return None
        shape = shapes.get(name)
        meta = grip_anchor_meta(rig, shape)
        if meta and meta.get("grip_center") is not None:
            gc = meta["grip_center"]
            return mul(res["root"], hands[name]), (w[0] + float(gc[0]), w[1] + float(gc[1]))
        if shape and (rig.get("grip_anchors_local") or (rig.get("skeleton") or {}).get("grip_anchors_local")):
            return None
        grip = float((rig.get("skeleton") or {}).get("grip_px", 12))
        return mul(res["root"], hands[name]), (w[0], w[1] + grip)
    if authored_at is None:
        return None
    part = an.get("part", "root")
    # Any skeleton.joints name (not only hand aliases) must drive the anchor — SPX-19.
    jm = _joint_matrix(joints, part)
    if jm is not None:
        pm = jm
    elif part in hands:
        pm = hands[part]
    elif part == "head":
        pm = res.get("head")
    elif part in ("upper", "torso"):
        pm = res.get("upper")
    elif part == "root":
        pm = I
    else:
        # Static drawable part without a joint: rest-space point under the actor root.
        pm = I
    return mul(res["root"], pm or I), (float(authored_at[0]), float(authored_at[1]))


GAZE_DEFAULTS = {"pupil_px": [4.0, 2.5], "pupil_max_r": 6.0, "face_px": [3.0, 1.5]}


def gaze_pupils(overlay: ET.Element, max_r: float) -> list:
    """Small filled circles/ellipses of an eye overlay (pupils/irises). Empty for path-only art (then the whole eye
    overlay shifts by face_px instead)."""
    out = []
    for e in overlay.iter():
        t = e.tag.split("}")[-1]
        if t not in ("circle", "ellipse"):
            continue
        try:
            rx = float(e.get("r") or e.get("rx") or 0)
            ry = float(e.get("r") or e.get("ry") or 0)
        except ValueError:
            continue
        if 0 < max(rx, ry) <= max_r and (e.get("fill") or "") not in ("none", "", "#fff", "#ffffff"):
            out.append(e)
    return out
