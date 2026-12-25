"""Substitution loading, coverage tracker, and block staging solver."""
from __future__ import annotations

from ..util import load_json, require_major

STAGING_DEFAULTS = {"enabled": True, "margin_px": 16, "max_overlap": 0.12, "min_scale_factor": 0.6,
                    "prop_head_cover_max": 0.25, "prop_body_cover_max": 0.45}


def load_substitutions(project) -> list[dict]:
    rel = project.data["paths"].get("substitutions")
    if not rel:
        return []
    d = load_json(project.file(rel))
    require_major(d, {1}, "substitutions")
    return d["substitutions"]


class Coverage:
    def __init__(self, subs):
        self.subs = {(s["type"], s["requested"]): s for s in subs}
        self.used, self.missing, self.warnings = {}, [], []

    def need(self, typ, requested, available: bool, where: str):
        """Return the value to use; register substitution or missing."""
        if available:
            return requested
        s = self.subs.get((typ, requested))
        if s is None:
            self.missing.append({"type": typ, "requested": requested, "where": where})
            return None
        key = f"{typ}:{requested}"
        u = self.used.setdefault(key, {**s, "where": []})
        u["where"].append(where)
        return s.get("use")


def _eyes(av, rig_id, want, cov, where):
    e = cov.need("expression", f"{rig_id}:{want}", want in av.get("eyes", {}), where)
    return e.split(":")[-1] if e else None


def _rect_cover(a, b):
    """fraction of rect b covered by rect a"""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / area


def solve_staging(block_id, actors: list[dict], library, W, H, cfg) -> list[dict]:
    """(0.3) generic world staging: keep every body inside the frame and limit body overlap by spreading x positions,
    then shrinking the block's actors if they cannot fit. Mutates actors (x, scale); returns correction records."""
    from ..compose import body_box
    if not cfg.get("enabled", True) or not actors:
        return []
    m, ov = float(cfg.get("margin_px", 16)), float(cfg.get("max_overlap", 0.12))
    corr = []

    def ext(a):
        b = body_box(a, library.rig(a["rig"]), W, H)
        return b[0], b[2]
    order = sorted(actors, key=lambda a: (a["x"], a["instance_id"]))
    widths = [ext(a)[1] - ext(a)[0] for a in order]
    need = sum(widths) - ov * sum(min(widths[i], widths[i + 1]) for i in range(len(widths) - 1))
    avail = W - 2 * m
    if need > avail:
        k = max(float(cfg.get("min_scale_factor", 0.6)), avail / need)
        for a in order:
            corr.append({"block": block_id, "actor": a["instance_id"], "kind": "scale", "from": round(a["scale"], 4), "to": round(a["scale"] * k, 4)})
            a["scale"] *= k
    old = {a["instance_id"]: a["x"] for a in order}
    for _ in range(3):
        for i, a in enumerate(order):  # left -> right
            x0, x1 = ext(a)
            lo = m if i == 0 else ext(order[i - 1])[1] - ov * min(x1 - x0, ext(order[i - 1])[1] - ext(order[i - 1])[0])
            if x0 < lo:
                a["x"] += (lo - x0) / W
        for i in range(len(order) - 1, -1, -1):  # right -> left
            a = order[i]
            x0, x1 = ext(a)
            hi = W - m if i == len(order) - 1 else ext(order[i + 1])[0] + ov * min(x1 - x0, ext(order[i + 1])[1] - ext(order[i + 1])[0])
            if x1 > hi:
                a["x"] -= (x1 - hi) / W
    for a in order:  # (0.4.1) frame containment wins over the overlap limit: no body is ever pushed out of frame
        x0, x1 = ext(a)
        if x0 < m:
            a["x"] += (m - x0) / W
        elif x1 > W - m:
            a["x"] -= (x1 - (W - m)) / W
    for a in order:
        if abs(a["x"] - old[a["instance_id"]]) > 1e-6:
            a["x"] = round(a["x"], 5)
            corr.append({"block": block_id, "actor": a["instance_id"], "kind": "move_x", "from": round(old[a["instance_id"]], 5), "to": a["x"]})
    return corr
