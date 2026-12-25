"""2D SVG affine matrix helpers and angle file wrapper parsing."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

from ..svgsafe import tag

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
