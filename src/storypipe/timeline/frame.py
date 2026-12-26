"""Top-level frame_state evaluator combining body, face, props, camera, and captions."""
from __future__ import annotations

from ..rigmotion import ease
from .body import _freeze_detached

from ..interact import prop_states
from .body import animation_of, part_flight_at, setup_start
from .motion_state import _body_state, _secondary, view_of

def frame_state(tl: dict, plan: dict, f: int) -> dict:
    """Resolve the visual state of frame f (pure function of timeline+plan)."""
    if f >= tl["black_from_frame"]:
        return {"frame": f, "black": True}
    si = next(i for i, s in enumerate(tl["shots"]) if s["start_frame"] <= f < s["end_frame"])
    sh, ts = plan["shots"][si], tl["shots"][si]
    step = tl["samples_per_frame"]
    anim = animation_of(plan)

    def active_at(F):
        act = [e for e in tl.get("events", []) if e["shot_id"] == sh["shot_id"] and e["start_frame"] <= F < e["end_frame"]]
        if anim.get("channel_order") == "start":  # (0.6) overlapping events of one channel: the later start wins, not list order
            act.sort(key=lambda e: (e["start_frame"], e.get("index", 0)))
        return act
    active = active_at(f)
    if any(e["channel"] == "cut_to_black" for e in active):
        return {"frame": f, "black": True}

    expo = {**(anim.get("exposure") or {}), **(sh.get("exposure") or {})}
    s0 = setup_start(tl, sh["shot_id"], f) if anim else ts["start_frame"]

    def sample(channel, F, iid=None):
        """(0.6) exposure: a channel shot on n's shows the drawing of the first frame of its cell; cells restart at every
        camera set-up (no cell spans a cut). A 'hold' event freezes the channel at its start frame for its window."""
        for e in active_at(F):
            if e["channel"] == "hold" and str(e["value"]) in (channel, "all") and e.get("target") in (None, iid):
                return max(e["start_frame"], s0)
        n = int(expo.get(channel, 1))
        return F if n <= 1 else s0 + ((F - s0) // n) * n

    def actor_row(a, F, act):
        iid = a["instance_id"]
        Ff = sample("face", F, iid)
        c = Ff * step + step // 2
        vis = "X"
        role = a.get("role")
        for ln in tl["lines"]:
            if ln["shot_id"] != sh["shot_id"] or not (ln["start_sample"] <= c < ln["end_sample"]):
                continue
            turns = ln.get("speaker_turns") or []
            if turns:
                turn = next((t for t in turns if t["start_sample"] <= c < t["end_sample"]), None)
                speaking = bool(turn) and turn.get("role") == role
            else:
                speaking = ln["speaker"] == iid
            if speaking:
                for cu in ln["mouth_cues"]:
                    if cu["start_sample"] <= c < cu["end_sample"]:
                        vis = cu["viseme"]
                        break
        blink = Ff in set(tl["blinks"].get(f"{sh['shot_id']}/{iid}", []))
        eyes = a["expression"]
        for e in (act if Ff == F else active_at(Ff)):
            if e["channel"] == "expression" and e["target"] == iid:
                eyes = e["value"]
        row = {"instance_id": iid, "viseme": vis, "eyes": "blink" if blink and eyes == a["expression"] else eyes, "mood": eyes}
        Fb = sample("body", F, iid)
        actb = act if Fb == F else active_at(Fb)
        row.update(_body_state(tl, plan, sh, a, Fb, Fb * step + step // 2, actb))
        v = view_of(a, actb)
        if v:
            row["view"] = v
        if a.get("secondary") and anim.get("secondary") and a.get("secondary_enabled", True):
            sec = _secondary(tl, plan, sh, a, Fb, s0)
            if sec:
                row["secondary"] = sec
        if Fb != F:
            row["exposed_from"] = Fb
        flight = part_flight_at(tl, iid, f)
        if flight:
            row["part_flight"] = flight
            row["painted_clip"] = {"flight": flight}
        return row
    actors = [actor_row(a, f, active) for a in sh["actors"]]
    _freeze_detached(tl, plan, actors, f)
    seq = {}
    pending = {}
    for e in tl.get("events", []):
        if e["channel"] != "sequence":
            continue
        key = str(e.get("target") or e["value"])
        if e["start_frame"] <= f:
            seq[key] = e["start_frame"]
        elif key not in seq:
            pending[key] = e["start_frame"]
    # A sequence event holds the first image until its start frame. Without an event the sequence still starts at frame 0.
    for key, start in pending.items():
        seq.setdefault(key, start)
    rhythm = [e for e in tl.get("events", []) if e["channel"] == "rhythm" and e["start_frame"] <= f < e["end_frame"]]
    cap = next((c for c in tl["captions"] if c["start_frame"] <= f < c["end_frame"]), None)
    zoom = 1.0
    Fc = sample("camera", f)
    for e in tl.get("events", []):
        if e["channel"] != "camera_zoom" or e["shot_id"] != sh["shot_id"] or e["start_frame"] > Fc:
            continue
        if anim.get("cut_policy") == "snap" and e["start_frame"] < s0:
            if e.get("persist"):  # (0.6) a zoom ends at the cut unless it explicitly persists (at its target) into the next set-up
                zoom = float(e["value"])
            continue
        if Fc >= e["end_frame"] and not e.get("persist"):
            continue
        n = int(e.get("ease_frames") or 0)
        if e.get("curve"):  # (0.6) explicit camera curve (linear | ease_in | ease_out | ease_in_out | overshoot)
            k = ease(min(1.0, (Fc - e["start_frame"] + 1) / (n + 1)), e["curve"]) if n else 1.0
        else:
            k = ease(min(1.0, (Fc - e["start_frame"] + 1) / (n + 1))) if n else 1.0
            k = k * k * (3 - 2 * k) if n else 1.0
        zoom = zoom + (float(e["value"]) - zoom) * k
    out = {"frame": f, "black": False, "shot_index": si, "shot_id": sh["shot_id"], "shot_frame": f - ts["start_frame"],
           "actors": actors, "caption": cap, "zoom": zoom,
           "effects": [e["value"] for e in active if e["channel"] == "effect"],
           **({"sequence_starts": seq} if seq else {}),
           **({"rhythm": rhythm} if rhythm else {}),
           **({"overlays": [e for e in active if e["channel"] == "overlay"]} if any(e["channel"] == "overlay" for e in active) else {}),
           **({"shimmer": [e for e in active if e["channel"] == "shimmer"]} if any(e["channel"] == "shimmer" for e in active) else {})}
    cut = None
    for c in tl.get("cuts", []):
        if c["shot_id"] == sh["shot_id"] and c["start_frame"] <= f:
            cut = c["index"]
    if cut is not None:
        out["cut"] = cut
    if (any(e["channel"] == "prop" for e in tl.get("events", [])) and sh.get("props")) or any(p.get("held_by") for p in sh.get("props", [])):
        by = {a["instance_id"]: a for a in sh["actors"]}
        ps = prop_states(tl, plan, sh, sample("body", f), lambda iid, F: actor_row(by[iid], F, active_at(F)))
        if ps:
            out["props"] = ps
    return out
