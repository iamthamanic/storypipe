"""SVG path anchor parsing, attachment placement, and outfit layering (extracted from rigmotion.py)."""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET

from ..svgsafe import tag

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
    from .affine import I, apply, mul, parse_transform
    from .pose import _parents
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


def apply_attachments(g: ET.Element, prefix: str, rig: dict, angle: str, art_loader, head_angle: str | None = None) -> list[dict]:
    """Place rig attachments on per-view anchors inside their parent part (so they inherit every head/body transform and
    the angle's mirror wrapper). Inline art listed in 'replaces' is removed. Returns placement records (for QA/tests)."""
    out = []
    atts = rig.get("attachments") or {}
    if not atts:
        return out
    from .affine import I, apply, mul, parse_transform
    from .pose import _parents
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    for name, att in sorted(atts.items()):
        for rid in att.get("replaces", []):
            el = by_id.get(f"{prefix}_{rid}")
            if el is not None and parents.get(el) is not None:
                parents[el].remove(el)
        vs = (att.get("views") or {}).get(angle)
        if head_angle and head_angle != angle:  # (0.6) a head attachment follows the head view (earring side, z order)
            hv = (att.get("views") or {}).get(head_angle)
            if (hv or {}).get("parent", "head") == "head" and ((vs or {}).get("parent", "head") == "head"):
                vs = hv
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


# ---------------------------------------------------------------- (0.4) wardrobe: outfit layers on one base rig
def apply_outfit(g: ET.Element, prefix: str, rig: dict, angle: str, outfit: str | None, art_loader) -> list[dict]:
    """Dress the appended base with an outfit from rig 'outfits' (series data, no character knowledge):
    outfits.<name>.views.<angle> = {swap: {part: art}, add: [{name, art, parent, z}], hide: [part],
    variants: {part: {variant: art|""}}}.
    'swap' replaces a named part's drawing (the part keeps its id/transform, so poses still drive it); 'add' inserts a new
    layer inside a parent part (it inherits every pose transform); 'hide' removes inline parts. Must run before apply_pose.
    Pose/sit variants are resolved later via outfit_part_variant (SPX-21) — not here.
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
    from .pose import _parents, swap_part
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
