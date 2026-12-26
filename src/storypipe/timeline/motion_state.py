"""Per-frame body pose, view, secondary motion, and gaze evaluation."""
from __future__ import annotations

import math

from ..rigmotion import ease
from .body import _drift, animation_of, key_at, setup_start

def _body_state(tl, plan, sh, a, f, center, active) -> dict:
    """(0.3) pose tween, hand overrides, body motions and talk accent for one actor; empty for v0.2 plans."""
    out = {}
    iid = a["instance_id"]
    d = plan.get("director") or {}
    anim = animation_of(plan)
    tween = int(d.get("pose_tween_frames", 3))
    ez = d.get("pose_ease", "linear")
    snap = anim.get("cut_policy") == "snap"
    s0 = setup_start(tl, sh["shot_id"], f) if snap else None
    pev = sorted([e for e in tl.get("events", []) if e["shot_id"] == sh["shot_id"] and e["channel"] == "pose" and e["target"] == iid
                  and e["start_frame"] <= f], key=lambda e: (e["start_frame"], e.get("end_frame", 0)))
    base = a.get("pose") or "neutral"
    cur, prev, w = base, base, 1.0
    extra = {}
    for e in pev:
        if f < e["end_frame"]:
            prev, cur = cur, e["value"] or base
            w = ease(min(1.0, (f - e["start_frame"] + 1) / (tween + 1)), ez) if tween > 0 else 1.0
            if snap and e["start_frame"] < s0:  # (0.6) cut policy snap: a transition never continues into a new set-up
                w = 1.0
        else:  # ended: blend back to the pose that was active before it
            if f - e["end_frame"] < tween and cur == base:
                prev, cur = e["value"] or base, base
                w = min(1.0, (f - e["end_frame"] + 1) / (tween + 1))
                if snap and e["end_frame"] < s0:
                    w = 1.0
    for e in active:  # (0.4) interaction clips: pose key sequences resolved by the director (rig 'clips')
        if e["channel"] == "clip" and e.get("target") == iid and e.get("keys"):
            keys = e["keys"]
            ki, kt, wrapped = key_at(keys, f - e["start_frame"], e.get("loop"))
            prev = keys[ki - 1]["pose"] if ki > 0 else (keys[-1]["pose"] if wrapped else cur)
            k = keys[ki]
            cur = k["pose"]
            n = int(k.get("tween", tween))  # (0.6) per-key transition length and curve; 0 = exact drawing change
            w = ease(min(1.0, (kt + 1) / (n + 1)), k.get("ease", ez)) if n > 0 else 1.0
            if snap and f - kt < s0 <= f:
                w = 1.0
            extra = {kk: v for kk, v in (("key", ki), ("kind", k.get("kind")), ("via", k.get("via")), ("drift", _drift(k, kt, n)))
                     if v is not None}
            pev = pev or [e]
    for e in tl.get("events", []):  # a finished clip blends back to the resting pose, or (0.6, end hold) keeps its last key
        if (e["channel"] == "clip" and e.get("target") == iid and e.get("keys") and e["shot_id"] == sh["shot_id"]
                and not any(x is e for x in active)):
            if e.get("end") == "hold" and e["end_frame"] <= f and not any(
                    x["channel"] in ("pose", "clip") and x.get("target") == iid and x["shot_id"] == sh["shot_id"]
                    and e["end_frame"] <= x["start_frame"] <= f for x in tl.get("events", [])):
                last = e["keys"][-1]
                prev = cur = last["pose"]
                w = 1.0
                dr = _drift(last, max(1, last["frames"]), int(last.get("tween", tween)))
                extra = {"key": len(e["keys"]) - 1, "held": True, **({"drift": dr} if dr else {})}
                pev = pev or [e]
            elif e.get("end") != "hold" and e["end_frame"] <= f < e["end_frame"] + tween:
                prev, w = e["keys"][-1]["pose"], ease(min(1.0, (f - e["end_frame"] + 1) / (tween + 1)), ez)
                if snap and e["end_frame"] < s0:
                    w = 1.0
                pev = pev or [e]
    if pev or base != "neutral":
        out["pose"] = {"from": prev, "to": cur, "w": round(w, 4), **extra}
        if anim.get("key_swaps") == "at_key":
            out["pose"]["swap"] = "at_key"
    hands = {}
    body = []
    for e in active:
        if e.get("target") != iid:
            continue
        if e["channel"] == "hand":
            side, _, shape = str(e["value"]).partition(":")
            for h in (["left_hand", "right_hand"] if side == "both" else [side + "_hand" if not side.endswith("_hand") else side]):
                hands[h] = shape
        elif e["channel"] == "body":
            body.append({"value": e["value"], "t": f - e["start_frame"], "dur": e["end_frame"] - e["start_frame"],
                         "intensity": e.get("intensity", 1.0)})
    for e in tl.get("events", []):  # (0.4) a finished walk keeps its travel until the end of the shot (no snap back)
        if (e["channel"] == "body" and e.get("value") == "walk" and e.get("target") == iid and e["shot_id"] == sh["shot_id"]
                and e["end_frame"] <= f):
            body.append({"value": "walk", "t": e["end_frame"] - e["start_frame"], "dur": e["end_frame"] - e["start_frame"],
                         "intensity": e.get("intensity", 1.0), "done": True})
    if hands:
        out["hands"] = hands
    gz = gaze_of(sh, a, active)
    if gz:
        out["gaze"] = gz
    if body:
        out["body"] = body
    tm = d.get("talk_motion")
    if tm and (tm.get("head_deg") or tm.get("bob_px")):
        step = tl["samples_per_frame"]
        for ln in tl["lines"]:
            if ln["speaker"] != iid or ln["shot_id"] != sh["shot_id"] or not (ln["start_sample"] <= center < ln["end_sample"] + step * 6):
                continue
            best = 0.0
            for wd in ln.get("words", []):
                st = wd["start_sample"] // step
                if st <= f < st + 6:
                    k = float(tm.get("emphasis_gain", 2.0)) if (wd.get("text", "").endswith("!") or (wd.get("text", "").isupper() and len(wd.get("text", "")) > 1)) else 1.0
                    best = max(best, k * (1.0 - (f - st) / 6.0))
            if best:
                out["talk"] = round(best, 4)
    return out


def view_of(a: dict, active: list) -> dict | None:
    """(0.6) independent head / body views: the actor's planned head_view, changed by 'view' events
    (value <view> = both, head:<view>, body:<view>). None when head and body share the planned view (legacy)."""
    body = head = a["angle"]
    head = a.get("head_view") or head
    changed = bool(a.get("head_view"))
    for e in active:
        if e["channel"] == "view" and e.get("target") == a["instance_id"]:
            part, _, v = str(e["value"]).rpartition(":")
            if part in ("", "body"):
                body = v
            if part in ("", "head"):
                head = v
            changed = True
    return {"body": body, "head": head} if changed else None


def _secondary(tl, plan, sh, a, f, s0) -> dict:
    """(0.6) secondary pass (follow-through / overlap): each secondary joint rotates against the recent velocity of its
    driver (torso / head degrees, root travel px), delayed by `delay` frames and decaying with `decay`, so it trails the
    primary motion and settles to rest once the driver stops. History never reaches before the set-up start (no leak over
    a cut). The primary pass is not changed; hands cannot be secondary (validated), so grips and lip-sync are untouched."""
    from ..rigmotion import motion
    spec = a["secondary"]
    poses, facing = spec.get("poses") or {}, int(spec.get("facing", 0))
    step = tl["samples_per_frame"]
    memo = {}

    def drivers(F):
        if F not in memo:
            act = [e for e in tl.get("events", []) if e["shot_id"] == sh["shot_id"] and e["start_frame"] <= F < e["end_frame"]]
            row = _body_state(tl, plan, sh, a, F, F * step + step // 2, act)
            pz = row.get("pose") or {}
            pa, pb, w = poses.get(pz.get("from"), {}), poses.get(pz.get("to", a.get("pose")), {}), float(pz.get("w", 1.0))
            mot = motion(row.get("body", []), facing)
            lerp = lambda k: float(pa.get(k, 0)) + (float(pb.get(k, 0)) - float(pa.get(k, 0))) * w
            ra, rb = pa.get("root", [0, 0]), pb.get("root", [0, 0])
            memo[F] = {"torso": lerp("torso") + mot["torso"], "head": lerp("head") + mot["head"],
                       "root_x": ra[0] + (rb[0] - ra[0]) * w + mot["dx"], "root_y": ra[1] + (rb[1] - ra[1]) * w + mot["dy"]}
        return memo[F]
    out = {}
    for jn, sec in sorted((spec.get("joints") or {}).items()):
        delay, decay = int(sec.get("delay", 2)), float(sec.get("decay", 3.0))
        gain, lim, drv = float(sec.get("gain", 1.0)), float(sec.get("max_deg", 25.0)), sec["driver"]
        acc = 0.0
        for i in range(int(math.ceil(4 * decay)) + 1):
            F = f - delay - i
            if F - 1 < s0:
                break
            acc += (drivers(F)[drv] - drivers(F - 1)[drv]) * math.exp(-i / decay)
        deg = max(-lim, min(lim, -gain * acc))
        if abs(deg) >= 1e-3:
            out[jn] = round(deg, 4)
    return out


GAZE_DIRS = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "up": (0.0, -1.0), "down": (0.0, 1.0), "camera": (0.0, 0.0)}


def gaze_of(sh: dict, a: dict, active: list) -> dict | None:
    """(0.4) look/gaze: active 'look' event for the actor, else the actor's planned look_at. Direction in screen terms:
    another actor id (towards that actor), scene_partner, camera, left/right/up/down, or 'away' (from the shot speaker)."""
    tgt = a.get("look_at")
    for e in active:
        if e["channel"] == "look" and e.get("target") == a["instance_id"]:
            tgt = e["value"]
    if not tgt:
        return None
    if tgt in GAZE_DIRS:
        dx, dy = GAZE_DIRS[tgt]
    else:
        other = sh["speaker"] if tgt == "away" else tgt
        if tgt == "scene_partner":  # the speaker, or (when this actor speaks) the shot focus / nearest other actor
            others = [x for x in sh["actors"] if x["instance_id"] != a["instance_id"]]
            pick = [x for x in others if x["instance_id"] in (sh.get("speaker"), sh.get("focus"))] or \
                sorted(others, key=lambda x: abs(x["x"] - a["x"]))
            other = pick[0]["instance_id"] if pick else None
        o = next((x for x in sh["actors"] if x["instance_id"] == other), None)
        if o is None or o["instance_id"] == a["instance_id"]:
            return None
        dx = 1.0 if o["x"] > a["x"] else -1.0
        dx, dy = (-dx, 0.0) if tgt == "away" else (dx, 0.0)
    return {"target": tgt, "dx": dx, "dy": dy}
