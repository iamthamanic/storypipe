"""Part flight/detach freeze, key-pose easing, drift, and setup-start helpers."""
from __future__ import annotations


def _freeze_detached(tl: dict, plan: dict, actors: list, f: int) -> None:
    """Record the actor pose at the detach frame so a flying part stops following later body motion."""
    for row in actors:
        flight = row.get("part_flight") or {}
        frames = {int(xf["detach_frame"]) for xf in flight.values()
                  if float(xf.get("detach") or 0) > 0 and xf.get("detach_frame") is not None and int(xf["detach_frame"]) < f}
        if not frames:
            continue
        snaps = {}
        for df in frames:
            from .frame import frame_state
            prev = frame_state(tl, plan, df)
            pa = next((a for a in prev.get("actors") or [] if a["instance_id"] == row["instance_id"]), None)
            shot = (plan.get("shots") or [None])[prev.get("shot_index", 0)] or {}
            placed = next((a for a in shot.get("actors") or [] if a.get("instance_id") == row["instance_id"]), {})
            if pa:
                snaps[df] = {"pose": pa.get("pose"), "body": pa.get("body"), "frame": df,
                             "shot_index": prev.get("shot_index"), "view": pa.get("view"),
                             "x": placed.get("x"), "ground_y": placed.get("ground_y"), "scale": placed.get("scale")}
        for xf in flight.values():
            snap = snaps.get(int(xf.get("detach_frame", f)))
            if snap:
                xf["freeze"] = snap


def _clip_parts(keys: list) -> bool:
    return any((k.get("painted") or k.get("detach")) for k in keys or [])


def part_flight_at(tl: dict, iid: str, f: int) -> dict:
    """Part flight state at frame f. A detach, or a clip with end hold, stays until a later key reattaches it.

    Clip events are shot-scoped, so the state is accumulated across earlier shots and blocks.
    """
    from ..painted import clip_painted, key_parts
    state = {}
    clips = [e for e in tl.get("events", [])
             if e.get("channel") == "clip" and e.get("target") == iid and e.get("keys") and _clip_parts(e["keys"])]
    clips.sort(key=lambda e: (e["start_frame"], e.get("end_frame", 0)))
    for e in clips:
        if e["start_frame"] > f:
            break
        keys = e["keys"]
        total = sum(max(1, int(k.get("frames", 1))) for k in keys)
        t = f - e["start_frame"]
        live = f < e["end_frame"] and t < total
        if live:
            state.update(clip_painted(keys, t, bool(e.get("loop"))))
            continue
        last = clip_painted(keys, total, False)
        reattach = any(state.get(name, {}).get("detach", 0) > 0 and xf.get("detach", 0) <= 0 for name, xf in last.items())
        if e.get("end") == "hold" or reattach or any(xf.get("detach", 0) > 0 for xf in last.values()):
            state.update(last)
            continue
        owned = set()
        for k in keys:
            owned |= set(key_parts(k))
        for name in owned:
            if state.get(name, {}).get("detach", 0) <= 0:
                state.pop(name, None)
    for name, xf in state.items():
        if float(xf.get("detach") or 0) > 0 and "detach_frame" not in xf:
            xf["detach_frame"] = _first_detach_frame(clips, name, f)
    return state


def _first_detach_frame(clips: list, part: str, f: int) -> int:
    from ..painted import clip_painted
    for e in clips:
        if e["start_frame"] > f:
            break
        keys = e["keys"]
        total = sum(max(1, int(k.get("frames", 1))) for k in keys)
        last_t = min(total, max(0, f - e["start_frame"]))
        for t in range(last_t + 1):
            xf = clip_painted(keys, t, bool(e.get("loop"))).get(part) or {}
            if float(xf.get("detach") or 0) > 0:
                return e["start_frame"] + t
        last = clip_painted(keys, total, False).get(part) or {}
        if float(last.get("detach") or 0) > 0 and e["start_frame"] + total <= f:
            return min(f, e["start_frame"] + max(0, total - 1))
    return f


def key_at(keys: list, t: int, loop: bool = False):
    """(0.6) which key of a key sequence is active t frames after its start: (index, frames into that key, wrapped)."""
    total = sum(max(1, k["frames"]) for k in keys)
    wrapped = bool(loop) and t >= total
    if loop:
        t %= total
    acc, ki = 0, len(keys) - 1
    for i, k in enumerate(keys):
        if t < acc + max(1, k["frames"]):
            ki = i
            break
        acc += max(1, k["frames"])
    kt = t - acc if t < total else max(1, keys[-1]["frames"])
    return ki, kt, wrapped


def _drift(k: dict, kt: int, n: int) -> dict | None:
    """(0.6) moving hold: after its transition a key keeps drifting (ease in-out) to the authored offset by its last frame."""
    mh = k.get("moving_hold")
    hold = max(1, k["frames"]) - n
    if not mh or hold <= 0 or kt < n:
        return None
    u = min(1.0, (kt - n + 1) / hold)
    u = u * u * (3 - 2 * u)
    out = {kk: round(float(mh[kk]) * u, 4) for kk in ("torso", "head") if kk in mh}
    if "root" in mh:
        out["root"] = [round(float(mh["root"][0]) * u, 3), round(float(mh["root"][1]) * u, 3)]
    return out


def setup_start(tl: dict, shot_id: str, f: int) -> int:
    """(0.6) first frame of the camera set-up (shot start or the latest cut of that shot) that frame f belongs to."""
    s0 = next(s["start_frame"] for s in tl["shots"] if s["shot_id"] == shot_id)
    for c in tl.get("cuts", []):
        if c["shot_id"] == shot_id and s0 <= c["start_frame"] <= f:
            s0 = c["start_frame"]
    return s0


def animation_of(plan: dict) -> dict:
    return plan.get("animation") or {}
