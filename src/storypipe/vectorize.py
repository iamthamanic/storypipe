"""Reference raster to SVG contours. OpenCV and potracer are optional authoring tools."""
import math

import numpy as np
from scipy import ndimage as ndi


def component(mask, seed, box):
    x0, y0, x1, y1 = box
    x, y = seed
    h, w = mask.shape
    if not (0 <= x0 <= x < x1 <= w and 0 <= y0 <= y < y1 <= h and mask[y, x]):
        raise ValueError("seed must lie on foreground inside the crop")
    labels, _ = ndi.label(mask[y0:y1, x0:x1])
    out = np.zeros_like(mask, dtype=bool)
    out[y0:y1, x0:x1] = labels == labels[y-y0, x-x0]
    return out


def snap(mask, points, radius):
    h, w = mask.shape
    for x, y in points:
        left, top = max(x-radius, 0), max(y-radius, 0)
        if not (0 <= x < w and 0 <= y < h and radius >= 0):
            raise ValueError("invalid snap region")
        ys, xs = np.nonzero(mask[top:y+radius+1, left:x+radius+1])
        if len(xs):
            xs, ys = xs + left, ys + top
            i = np.argmin((xs-x)**2 + (ys-y)**2)
            yield int(xs[i]), int(ys[i])


def to_path(mask, *, alphamax, opttol, up, blur, turdsize):
    import cv2
    import potrace
    if not mask.any():
        return []
    big = cv2.resize(mask.astype(np.uint8), None, fx=up, fy=up, interpolation=cv2.INTER_LINEAR) > 0
    big = cv2.GaussianBlur(big.astype(np.float32), (0, 0), blur) > 0.5
    plist = potrace.Bitmap(big).trace(turdsize=turdsize, alphamax=alphamax, opttolerance=opttol)
    out = []
    for curve in plist:
        s = curve.start_point; d = ["M%.1f %.1f" % (s.x / up, s.y / up)]
        for seg in curve.segments:
            if seg.is_corner:
                d.append("L%.1f %.1f L%.1f %.1f" % (seg.c.x / up, seg.c.y / up, seg.end_point.x / up, seg.end_point.y / up))
            else:
                d.append("C%.1f %.1f %.1f %.1f %.1f %.1f" % (seg.c1.x / up, seg.c1.y / up, seg.c2.x / up, seg.c2.y / up, seg.end_point.x / up, seg.end_point.y / up))
        out.append(" ".join(d) + " Z")
    return [o for o in out if not o.startswith("M0.0 ")]  # drop potrace's image-frame curve
def zhang_suen(mask):
    img = np.pad(mask.astype(np.uint8), 1)
    while True:
        changed = False
        for step in (0, 1):
            P = [np.roll(np.roll(img, -dy, 0), -dx, 1) for dy, dx in ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))]
            B = sum(P); A = sum(((P[i] == 0) & (P[(i + 1) % 8] == 1)).astype(int) for i in range(8))
            if step == 0: c = (P[0] * P[2] * P[4] == 0) & (P[2] * P[4] * P[6] == 0)
            else: c = (P[0] * P[2] * P[6] == 0) & (P[0] * P[4] * P[6] == 0)
            rm = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & c
            if rm.any(): img[rm] = 0; changed = True
        if not changed: break
    return img[1:-1, 1:-1] > 0
def centre_lines(lines_mask, *, min_len, step):
    """thin a mask of dark interior strokes to centre polylines -> smooth open paths"""
    if min_len < 2 or step < 1:
        raise ValueError("invalid line sampling")
    sk = zhang_suen(lines_mask)
    lab, n = ndi.label(sk, structure=np.ones((3, 3)))
    paths = []
    for i in range(1, n + 1):
        ys, xs = np.where(lab == i)
        if len(xs) < min_len: continue
        pts = list(zip(xs.tolist(), ys.tolist())); pset = set(pts)
        nb = lambda p: [(p[0] + dx, p[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx or dy) and (p[0] + dx, p[1] + dy) in pset]
        ends = [p for p in pts if len(nb(p)) == 1] or [pts[0]]
        # walk the longest path from an end point (BFS farthest)
        def bfs(s):
            seen = {s: None}; q = [s]
            for p in q:
                for n2 in nb(p):
                    if n2 not in seen: seen[n2] = p; q.append(n2)
            return q[-1], seen
        far, _ = bfs(ends[0]); far2, par = bfs(far)
        chain = [far2]
        while par[chain[-1]] is not None: chain.append(par[chain[-1]])
        if len(chain) < min_len: continue
        pts = chain[::step] + ([chain[-1]] if (len(chain) - 1) % step else [])
        pts = [(float(x), float(y)) for x, y in pts]
        # Catmull-Rom -> cubic Bezier
        d = "M%.1f %.1f" % pts[0]
        for j in range(len(pts) - 1):
            p0 = pts[j - 1] if j else pts[j]; p1 = pts[j]; p2 = pts[j + 1]; p3 = pts[j + 2] if j + 2 < len(pts) else p2
            c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6); c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
            d += " C%.1f %.1f %.1f %.1f %.1f %.1f" % (c1 + c2 + p2)
        paths.append(d)
    return paths

def trace_mask(mask, dark, *, closing, opening, inset, contour, lines):
    if min(closing, opening, inset) < 1 or mask.shape != dark.shape:
        raise ValueError("invalid morphology settings or mask shape")
    filled = ndi.binary_fill_holes(ndi.binary_closing(mask, iterations=closing))
    sil = ndi.binary_fill_holes(ndi.binary_opening(filled, iterations=opening))
    ink = dark & ndi.binary_erosion(sil, iterations=inset)
    return {"silhouette": to_path(sil, **contour), "lines": centre_lines(ink, **lines),
            "area": int(sil.sum())}


def bezier(p0, p1, p2, p3, n=24):
    return [tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d for a, b, c, d in zip(p0, p1, p2, p3))
            for t in [i / n for i in range(n + 1)]]
def wrist_union(hand, contour, o, e_f, hw, t0, axis_t, t_join, k_f=0.45, k_t=0.45, *, search_radius):
    """hand mask from the target with a flush wrist: the target wrist below t_join (measured along the target forearm axis)
    is replaced by a bridge whose sides leave the rig cuff corners exactly parallel to the rig forearm (e_f) and blend
    into the traced wrist sides at t_join -> potrace path (target px)."""
    import numpy as np, cv2
    from scipy import ndimage as ndi
    et = (math.sin(math.radians(axis_t)), -math.cos(math.radians(axis_t))); nt = (-et[1], et[0]); nf = (-e_f[1], e_f[0])
    H, W = hand.shape; yy, xx = np.mgrid[0:H, 0:W]
    tt = (xx - o[0]) * et[0] + (yy - o[1]) * et[1]
    hand = hand & (tt >= t_join)
    # silhouette side points at t_join along the target axis
    ss = []
    for sv in np.arange(-search_radius, search_radius, 0.25):
        x, y = (int(round(o[i] + et[i] * (t_join + 1.5) + nt[i] * sv)) for i in range(2))
        if 0 <= x < W and 0 <= y < H and hand[y, x]:
            ss.append(sv)
    if not ss:
        raise ValueError("wrist does not intersect mask")
    sm, sp = min(ss), max(ss)
    pm = (o[0] + et[0] * t_join + nt[0] * sm, o[1] + et[1] * t_join + nt[1] * sm)
    pp = (o[0] + et[0] * t_join + nt[0] * sp, o[1] + et[1] * t_join + nt[1] * sp)
    cm = (o[0] - nf[0] * hw, o[1] - nf[1] * hw); cp = (o[0] + nf[0] * hw, o[1] + nf[1] * hw)
    L = math.hypot(pm[0] - cm[0], pm[1] - cm[1])
    side_m = bezier(cm, (cm[0] + e_f[0] * L * k_f, cm[1] + e_f[1] * L * k_f), (pm[0] - et[0] * L * k_t, pm[1] - et[1] * L * k_t), pm)
    L = math.hypot(pp[0] - cp[0], pp[1] - cp[1])
    side_p = bezier(cp, (cp[0] + e_f[0] * L * k_f, cp[1] + e_f[1] * L * k_f), (pp[0] - et[0] * L * k_t, pp[1] - et[1] * L * k_t), pp)
    back = [(cp[0] + e_f[0] * t0, cp[1] + e_f[1] * t0), (cm[0] + e_f[0] * t0, cm[1] + e_f[1] * t0)]
    poly = back + side_m + side_p[::-1]
    br = np.zeros((H * 8, W * 8), np.uint8)
    cv2.fillPoly(br, [np.array([[int(round(x * 8 * 16)), int(round(y * 8 * 16))] for x, y in poly], np.int32)], 1, lineType=cv2.LINE_AA, shift=4)
    br = cv2.resize(br.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA) > 0.5
    # small overlap so the union has no seam
    union = hand | br | (ndi.binary_dilation(br, iterations=2) & ndi.binary_dilation(hand, iterations=2))
    union = ndi.binary_fill_holes(union)
    return to_path(union, **contour), (sm, sp)
