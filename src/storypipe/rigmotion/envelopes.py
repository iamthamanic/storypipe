"""Motion event curves (walk, shake, bounce, smear), easing, and root motion matrix."""
from __future__ import annotations

import math

from .affine import S, T, mul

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
                    from ..cel.walk_phase import walk_phase_from_distance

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
