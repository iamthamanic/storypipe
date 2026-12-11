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
EASINGS = ["linear", "overshoot"]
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
    return spec


def _lerp(a, b, w):
    return a + (b - a) * w


def blend(a: dict, b: dict, w: float) -> dict:
    """Interpolate two pose specs (numbers lerp; hands/front switch at w>=0.5)."""
    if w == 1.0:
        return b
    if w <= 0.0:
        return a
    out = {}
    for k in ("torso", "head"):
        out[k] = _lerp(float(a.get(k, 0)), float(b.get(k, 0)), w)
    ra, rb = a.get("root", [0, 0]), b.get("root", [0, 0])
    out["root"] = [_lerp(ra[0], rb[0], w), _lerp(ra[1], rb[1], w)]
    limbs = {}
    for lid in set(a.get("limbs", {})) | set(b.get("limbs", {})):
        la, lb = a.get("limbs", {}).get(lid, {}), b.get("limbs", {}).get(lid, {})
        limbs[lid] = {j: _lerp(float(la.get(j, 0)), float(lb.get(j, 0)), w) for j in ("shoulder", "elbow")}
        for j in LIMB_SCALES:  # (0.5) foreshortening factors lerp from 1.0
            if j in la or j in lb:
                limbs[lid][j] = _lerp(float(la.get(j, 1.0)), float(lb.get(j, 1.0)), w)
    out["limbs"] = limbs
    src = b if w >= 0.5 else a
    out["hands"], out["front"] = src.get("hands", {}), src.get("front", [])
    if src.get("parts"):
        out["parts"] = src["parts"]
    return out


# ---------------------------------------------------------------- procedural motion
def _env(t, dur, attack=3, release=3):
    if dur <= 0:
        return 0.0
    up = min(1.0, (t + 1) / max(1, attack))
    down = min(1.0, max(0.0, (dur - t) / max(1, release)))
    x = min(up, down)
    return x * x * (3 - 2 * x)


def motion(events: list[dict], facing: int, talk: float = 0.0, talk_cfg: dict | None = None) -> dict:
    """events: [{value, t, dur, intensity}] active body motions; returns local deltas."""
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
            walk_phase = (t // 3) % 2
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


def apply_pose(g: ET.Element, prefix: str, rig: dict, angle: str, spec: dict, mot: dict, hand_override: dict,
               hand_glyph, part_art=None) -> dict:
    """Mutate the appended base parts in g (ids prefixed with prefix_). Returns {"root": M, "head": M, "W": W}
    local-coordinate matrices for the actor root and for head-attached overlays (eyes/mouth)."""
    sk = rig["skeleton"]
    al = (sk.get("aliases") or {}).get(angle, {})
    pid = lambda name: f"{prefix}_{al.get(name, name)}"
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    hip = sk.get("hip", [150, 290])
    neck = sk.get("neck", [150, 170])
    gx, gy = rig.get("ground", [150, 434])
    root_xy = spec.get("root", [0, 0])
    root = mul(T(root_xy[0], root_xy[1]), motion_matrix(mot, gx, gy))
    # (0.4) drawing changes: pose 'parts' {part: variant} and the walk cycle (rig 'cycles.walk': {part, variants[]})
    swaps = dict(spec.get("parts") or {})
    cyc = (rig.get("cycles") or {}).get("walk")
    if cyc and mot.get("walk_phase") is not None and cyc.get("variants"):
        swaps[cyc.get("part", "legs")] = cyc["variants"][mot["walk_phase"] % len(cyc["variants"])]
    swapped = {}
    if swaps and part_art is not None:
        for part, variant in sorted(swaps.items()):
            el = by_id.get(pid(part))
            art = part_art(part, variant) if el is not None else None
            if art is not None:
                swap_part(el, art)
                swapped[part] = variant
    upper = R(float(spec.get("torso", 0)) + mot["torso"], hip[0], hip[1])
    head = mul(upper, R(float(spec.get("head", 0)) + mot["head"], neck[0], neck[1]))
    limbs = sk.get("limbs", {})
    hands_done = set()
    hand_m, wrists = {}, {}
    for lid, ld in limbs.items():
        el = by_id.get(pid(lid))
        if el is None:
            continue
        js = (spec.get("limbs") or {}).get(lid, {})
        res = _rewrite_limb(el, float(js.get("shoulder", 0)), float(js.get("elbow", 0)),
                            float(js.get("upper", 1.0)), float(js.get("reach", 1.0))) if js else None
        _wrap(el, parents, upper)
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
        _wrap(hel, parents, hm)
    for part in sk.get("upper_body", ["torso", "neck"]):
        el = by_id.get(pid(part))
        if el is not None and part not in limbs and part not in hands_done and part != sk.get("head", "head"):
            _wrap(el, parents, upper)
    hel = by_id.get(pid(sk.get("head", "head")))
    if hel is not None:
        _wrap(hel, parents, head)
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
    return {"root": root, "head": head, "upper": upper, "hands": hand_m, "wrists": wrists, "swapped": swapped}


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


POSE_KEYS = {"limbs", "hands", "front", "torso", "head", "root", "parts", "angles"}


def validate_rig(rig: dict) -> list[str]:
    """Structural checks for skeleton / pose data (no art judgement)."""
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
    if isinstance(poses, dict):
        limbs = set((sk or {}).get("limbs", {}))
        hands = set(rig.get("hands") or {})
        for name, spec in poses.items():
            if not isinstance(spec, dict):
                errs.append(f"pose {name} must be an object")
                continue
            if spec and sk is None:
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
                    if shape not in hands:
                        errs.append(f"pose {name}: hand shape {shape} not in rig hands")
                for k in ("torso", "head"):
                    if k in part and (not isinstance(part[k], (int, float)) or abs(part[k]) > 90):
                        errs.append(f"pose {name}: {k} must be degrees within +-90")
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
    names = set(pose_names(rig))
    for name, cl in (rig.get("clips") or {}).items():
        keys = (cl or {}).get("keys")
        if not keys:
            errs.append(f"clip {name} has no keys")
            continue
        for k in keys:
            if k.get("pose") not in names:
                errs.append(f"clip {name}: pose {k.get('pose')} not in rig poses")
            if not isinstance(k.get("frames", 4), int) or k.get("frames", 4) < 1:
                errs.append(f"clip {name}: frames must be a positive integer")
    parts = rig.get("parts") or {}
    for cname, cyc in (rig.get("cycles") or {}).items():
        for v in (cyc or {}).get("variants", []):
            if v not in parts.get((cyc or {}).get("part", "legs"), {}):
                errs.append(f"cycle {cname}: variant {v} not in parts.{(cyc or {}).get('part', 'legs')}")
    if isinstance(poses, dict):
        for name, spec in poses.items():
            for part, v in ((spec or {}).get("parts") or {}).items():
                if v not in parts.get(part, {}):
                    errs.append(f"pose {name}: part variant {part}/{v} not in rig parts")
    for an, spec in (rig.get("anchors") or {}).items():
        if not isinstance((spec or {}).get("at"), dict):
            errs.append(f"anchor {an} needs at{{angle: [x, y]}}")
    return errs


# ---------------------------------------------------------------- (0.3) anchored attachments (earrings, hats, badges...)
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}


def path_points(d: str):
    """Absolute end/control points of an SVG path (all commands, absolute and relative; arcs contribute end points)."""
    toks = TOKEN_RE.findall(d or "")
    pts, i, cmd = [], 0, None
    cx = cy = sx = sy = 0.0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                cx, cy = sx, sy
                continue
        if cmd is None:
            break
        U, rel = cmd.upper(), cmd.islower()
        n = _ARITY[U]
        try:
            v = [float(x) for x in toks[i:i + n]]
        except ValueError:
            break
        if len(v) < n:
            break
        i += n
        if U == "H":
            cx = cx + v[0] if rel else v[0]
            pts.append((cx, cy))
        elif U == "V":
            cy = cy + v[0] if rel else v[0]
            pts.append((cx, cy))
        elif U == "A":
            cx, cy = (cx + v[5], cy + v[6]) if rel else (v[5], v[6])
            pts.append((cx, cy))
        else:
            ox, oy = (cx, cy) if rel else (0.0, 0.0)
            for k in range(0, n, 2):
                pts.append((v[k] + ox, v[k + 1] + oy))
            cx, cy = pts[-1]
            if U == "M":
                sx, sy = cx, cy
                cmd = "l" if rel else "L"
    return pts


def anchor_point(part_el: ET.Element, spec: dict):
    """Anchor in the part element's own coordinates (before the part's transform).
    spec: {"at": [x, y]} explicit, or {"path": i, "point": "lowest"|"highest"|"leftmost"|"rightmost"|"center"} derived from
    the i-th <path> of the part, so the anchor follows the art (e.g. the ear lobe)."""
    if spec.get("at"):
        return tuple(float(v) for v in spec["at"])
    paths = list(part_el.iter(tag("path")))
    i = int(spec.get("path", 0))
    if i >= len(paths):
        return None
    pts = path_points(paths[i].get("d"))
    if not pts:
        return None
    # transforms between the part and that path
    m = I
    node_chain = []
    par = _parents(part_el)
    n = paths[i]
    while n is not part_el and n is not None:
        node_chain.append(n)
        n = par.get(n)
    for n in reversed(node_chain):
        m = mul(m, parse_transform(n.get("transform")))
    pts = [apply(m, x, y) for x, y in pts]
    how = spec.get("point", "lowest")
    if how == "lowest":
        p = max(pts, key=lambda t: (t[1], -abs(t[0])))
    elif how == "highest":
        p = min(pts, key=lambda t: t[1])
    elif how == "leftmost":
        p = min(pts, key=lambda t: t[0])
    elif how == "rightmost":
        p = max(pts, key=lambda t: t[0])
    else:
        p = (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))
    off = spec.get("offset", [0, 0])
    return (p[0] + off[0], p[1] + off[1])


def apply_attachments(g: ET.Element, prefix: str, rig: dict, angle: str, art_loader) -> list[dict]:
    """Place rig attachments on per-view anchors inside their parent part (so they inherit every head/body transform and
    the angle's mirror wrapper). Inline art listed in 'replaces' is removed. Returns placement records (for QA/tests)."""
    out = []
    atts = rig.get("attachments") or {}
    if not atts:
        return out
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    for name, att in sorted(atts.items()):
        for rid in att.get("replaces", []):
            el = by_id.get(f"{prefix}_{rid}")
            if el is not None and parents.get(el) is not None:
                parents[el].remove(el)
        vs = (att.get("views") or {}).get(angle)
        if not vs or vs.get("hidden"):
            out.append({"attachment": name, "angle": angle, "hidden": True})
            continue
        parent = by_id.get(f"{prefix}_{vs.get('parent', 'head')}")
        anchor_part = by_id.get(f"{prefix}_{vs['anchor'].get('part', vs.get('parent', 'head'))}")
        if parent is None or anchor_part is None:
            out.append({"attachment": name, "angle": angle, "error": "parent or anchor part missing"})
            continue
        p = anchor_point(anchor_part, vs["anchor"])
        if p is None:
            out.append({"attachment": name, "angle": angle, "error": "anchor path missing"})
            continue
        # anchor part coords -> parent coords (transforms strictly between them, incl. the anchor part's own)
        m = I
        n, chain = anchor_part, []
        while n is not parent and n is not None:
            chain.append(n)
            n = parents.get(n)
        for n in reversed(chain):
            m = mul(m, parse_transform(n.get("transform")))
        ax, ay = apply(m, *p)
        art = art_loader(name)
        if art is None:
            out.append({"attachment": name, "angle": angle, "error": "art missing"})
            continue
        sc = float(vs.get("scale", att.get("scale", 1.0)))
        rot = float(vs.get("rotate", att.get("rotate", 0.0)))
        ag = ET.Element(tag("g"), {"id": f"{prefix}_att_{name}", "transform": f"translate({ax:.2f} {ay:.2f}) rotate({rot:.2f}) scale({sc:.4f})"})
        for c in art:
            ag.append(copy.deepcopy(c))
        z = vs.get("z", "front")
        kids = list(parent)
        if isinstance(z, dict) and z.get("before"):
            tgt = by_id.get(f"{prefix}_{z['before']}")
            idx = kids.index(tgt) if tgt is not None and tgt in kids else 0
            parent.insert(idx, ag)
        elif z == "back":
            parent.insert(0, ag)
        else:
            parent.append(ag)
        out.append({"attachment": name, "angle": angle, "parent": vs.get("parent", "head"), "anchor_local": [round(ax, 2), round(ay, 2)],
                    "z": z})
    return out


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


# ---------------------------------------------------------------- (0.4) wardrobe: outfit layers on one base rig
def apply_outfit(g: ET.Element, prefix: str, rig: dict, angle: str, outfit: str | None, art_loader) -> list[dict]:
    """Dress the appended base with an outfit from rig 'outfits' (series data, no character knowledge):
    outfits.<name>.views.<angle> = {swap: {part: art}, add: [{name, art, parent, z}], hide: [part]}.
    'swap' replaces a named part's drawing (the part keeps its id/transform, so poses still drive it); 'add' inserts a new
    layer inside a parent part (it inherits every pose transform); 'hide' removes inline parts. Must run before apply_pose.
    art_loader(name) -> list of SVG elements (ids already prefixed) or None."""
    out = []
    if not outfit:
        return out
    spec = (rig.get("outfits") or {}).get(outfit)
    if spec is None:
        return [{"outfit": outfit, "angle": angle, "error": "unknown outfit"}]
    vs = (spec.get("views") or {}).get(angle)
    if vs is None:
        return [{"outfit": outfit, "angle": angle, "error": "outfit has no art for this view"}]
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    for part in sorted(vs.get("swap") or {}):
        el = by_id.get(f"{prefix}_{part}")
        art = art_loader(part) if el is not None else None
        if art is None:
            out.append({"outfit": outfit, "angle": angle, "swap": part, "error": "part or art missing"})
            continue
        swap_part(el, art)
        out.append({"outfit": outfit, "angle": angle, "swap": part})
    for lay in vs.get("add") or []:
        parent = by_id.get(f"{prefix}_{lay.get('parent', 'torso')}")
        art = art_loader(lay["name"]) if parent is not None else None
        if art is None:
            out.append({"outfit": outfit, "angle": angle, "add": lay["name"], "error": "parent or art missing"})
            continue
        lg = ET.Element(tag("g"), {"id": f"{prefix}_outfit_{lay['name']}"})
        for c in art:
            lg.append(copy.deepcopy(c))
        z = lay.get("z", "front")
        kids = list(parent)
        if isinstance(z, dict) and z.get("before"):
            tgt = by_id.get(f"{prefix}_{z['before']}")
            parent.insert(kids.index(tgt) if tgt is not None and tgt in kids else 0, lg)
        elif z == "back":
            parent.insert(0, lg)
        else:
            parent.append(lg)
        out.append({"outfit": outfit, "angle": angle, "add": lay["name"]})
    for part in vs.get("hide") or []:
        el = by_id.get(f"{prefix}_{part}")
        if el is not None and parents.get(el) is not None:
            parents[el].remove(el)
            out.append({"outfit": outfit, "angle": angle, "hide": part})
    return out


def outfit_art_names(rig: dict, outfit: str, angle: str) -> list[str]:
    vs = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(angle) or {}
    return sorted(vs.get("swap") or {}) + [l["name"] for l in vs.get("add") or []]


# ---------------------------------------------------------------- (0.4) anchors (hands, face, ...) for props and gaze
def matrix_angle(m) -> float:
    return math.degrees(math.atan2(m[1], m[0]))


def anchor_local(rig: dict, angle: str, res: dict, name: str):
    """Local-art point + local matrix of an anchor after posing. Hands come from the skeleton (wrist + grip offset along
    the forearm); other anchors from rig 'anchors' {name: {part: head|upper|root|<hand id>, at: {angle: [x, y]}}}.
    Returns (matrix, (x, y)) or None."""
    an = (rig.get("anchors") or {}).get(name) or {}
    hands = res.get("hands") or {}
    if name in hands and not an.get("at", {}).get(angle):
        w = (res.get("wrists") or {}).get(name)
        if w is None:
            return None
        grip = float((rig.get("skeleton") or {}).get("grip_px", 12))
        return mul(res["root"], hands[name]), (w[0], w[1] + grip)
    at = (an.get("at") or {}).get(angle)
    if at is None:
        return None
    part = an.get("part", "root")
    pm = hands.get(part) if part in hands else res.get("head") if part == "head" else res.get("upper") if part in ("upper", "torso") else I
    return mul(res["root"], pm or I), (float(at[0]), float(at[1]))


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
