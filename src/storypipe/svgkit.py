"""Deterministic SVG primitives for trusted, authored geometry in absolute coordinates."""
from __future__ import annotations

import math
import re
from xml.sax.saxutils import escape


def f(v: float) -> str:
    if not math.isfinite(v):
        raise ValueError("nonfinite coordinate")
    s = ("%.2f" % v).rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def P(*pts) -> str:
    return " ".join(f(x) + " " + f(y) for x, y in pts)


def mir(d: str, axis: float) -> str:
    toks = re.findall(r"[A-Za-z]|-?[0-9]*\.?[0-9]+", d)
    out = []
    ex = True
    cmd = ""
    arc_idx = 0
    for t in toks:
        if t.isalpha():
            out.append(t)
            if t not in "MLCQSTAZz":
                raise ValueError(f"unsupported mirror command {t}")
            cmd = t.upper()
            ex = True
            arc_idx = 0
            continue
        if cmd == "A":
            if arc_idx == 4:
                out.append("0" if t == "1" else "1")
            elif arc_idx == 5:
                out.append(f(2.0 * axis - float(t)))
            else:
                out.append(t)
            arc_idx = (arc_idx + 1) % 7
        else:
            out.append(f(2.0 * axis - float(t)) if ex else t)
            ex = not ex
    return " ".join(out)


def mir_items(items: list[str], axis: float) -> list[str]:
    return [re.sub(r'(?<![\w:-])d="([^"]*)"', lambda m: 'd="%s"' % mir(m.group(1), axis), s) for s in items]


def el(tagname: str, **a) -> str:
    return "<%s %s/>" % (tagname, " ".join('%s="%s"' % (k.replace("_", "-"), escape(str(v), {'"': '&quot;'})) for k, v in a.items()))


def path(d: str, fill: str = "none", stroke: str | None = None, sw: float = 1.0, **extra) -> str:
    if stroke is None:
        return el("path", d=d, fill=fill, **extra)
    return el("path", d=d, fill=fill, stroke=stroke, stroke_width=f(sw),
              stroke_linejoin="round", stroke_linecap="round", **extra)


def rrect(x0: float, y0: float, x1: float, y1: float, r: float, *, kappa: float) -> str:
    k = kappa * r
    return ("M%s L%s C%s %s %s L%s C%s %s %s L%s C%s %s %s L%s C%s %s %s Z" % (
        P((x0 + r, y0)), P((x1 - r, y0)), P((x1 - r + k, y0)), P((x1, y0 + r - k)), P((x1, y0 + r)),
        P((x1, y1 - r)), P((x1, y1 - r + k)), P((x1 - r + k, y1)), P((x1 - r, y1)),
        P((x0 + r, y1)), P((x0 + r - k, y1)), P((x0, y1 - r + k)), P((x0, y1 - r)),
        P((x0, y0 + r)), P((x0, y0 + r - k)), P((x0 + r - k, y0)), P((x0 + r, y0))))


def disc(cx: float, cy: float, r: float, *, kappa: float) -> str:
    return rrect(cx - r, cy - r, cx + r, cy + r, r, kappa=kappa)


def oval(cx: float, cy: float, rx: float, ry: float, *, kappa: float) -> str:
    kx, ky = kappa * rx, kappa * ry
    return (
        f"M{f(cx)} {f(cy-ry)} "
        f"C{f(cx+kx)} {f(cy-ry)} {f(cx+rx)} {f(cy-ky)} {f(cx+rx)} {f(cy)} "
        f"C{f(cx+rx)} {f(cy+ky)} {f(cx+kx)} {f(cy+ry)} {f(cx)} {f(cy+ry)} "
        f"C{f(cx-kx)} {f(cy+ry)} {f(cx-rx)} {f(cy+ky)} {f(cx-rx)} {f(cy)} "
        f"C{f(cx-rx)} {f(cy-ky)} {f(cx-kx)} {f(cy-ry)} {f(cx)} {f(cy-ry)} Z"
    )


def svgdoc(items: list[str], vb: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}">' + "".join(items) + "</svg>"


def unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    if not L:
        raise ValueError("coincident endpoints")
    return (dx / L, dy / L), L


def at(o, u, n, t, s):
    return (o[0] + u[0] * t + n[0] * s, o[1] + u[1] * t + n[1] * s)


def catmull_bezier(pts: list[tuple[float, float]], closed: bool = True, *, tension: float) -> str:
    if not math.isfinite(tension) or tension <= 0:
        raise ValueError("invalid tension")
    n = len(pts)
    if n < 2:
        return ""
    if n == 2:
        return f"M{f(pts[0][0])} {f(pts[0][1])} L{f(pts[1][0])} {f(pts[1][1])}" + (" Z" if closed else "")
    def get(i: int) -> tuple[float, float]:
        return pts[i % n] if closed else pts[max(0, min(n - 1, i))]
    out = [f"M{f(pts[0][0])} {f(pts[0][1])}"]
    count = n if closed else n - 1
    k = 6.0 / tension
    for i in range(count):
        p0, p1, p2, p3 = get(i - 1), get(i), get(i + 1), get(i + 2)
        c1x, c1y = p1[0] + (p2[0] - p0[0]) / k, p1[1] + (p2[1] - p0[1]) / k
        c2x, c2y = p2[0] - (p3[0] - p1[0]) / k, p2[1] - (p3[1] - p1[1]) / k
        out.append(f"C{f(c1x)} {f(c1y)} {f(c2x)} {f(c2y)} {f(p2[0])} {f(p2[1])}")
    if closed:
        out.append("Z")
    return " ".join(out)
