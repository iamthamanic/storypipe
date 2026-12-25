"""Timeline compiler: one 48 kHz sample clock; frames are half-open [start, end) at the animation fps.

Everything visual (shots, captions, mouths, blinks, effects) derives from aligned audio samples; nothing from guesses.
"""
from __future__ import annotations

import hashlib
import math
import re

from .align import norm, tokens
from .errors import StoryPipeError
from .interact import prop_states
from .rigmotion import ease
from .util import sha_json


def q(s: int, step: int) -> int:
    return (s + step // 2) // step


def caption_words(text: str, timed: list[dict]) -> list[dict]:
    """Whitespace words (keeping punctuation) carrying the timing of their tokens."""
    out, i = [], 0
    for raw in text.split():
        n = len(tokens(raw))
        if n == 0:
            if out:
                out[-1]["text"] += " " + raw
            continue
        ws = timed[i:i + n]
        i += n
        out.append({"text": raw, "start_sample": ws[0]["start_sample"], "end_sample": ws[-1]["end_sample"],
                    "measured": all(w["measured"] for w in ws), "tok": [i - n, i]})
    if i != len(timed):
        raise StoryPipeError("CAPTION_TOKEN_MISMATCH", f"caption words do not cover aligned tokens ({i}/{len(timed)})", stage="compile")
    return out


def wrap(words: list[str], max_chars: int) -> list[str]:
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def chunk_words(words: list[dict], cap: dict) -> list[list[dict]]:
    lo, hi = cap["chunk_words"]
    stand = {norm(w) for w in cap.get("standalone_words", [])}

    def fits(ws):
        ls = wrap([w["text"] for w in ws], cap["max_chars_per_line"])
        return len(ls) <= cap["max_lines"] and all(len(x) <= cap["max_chars_per_line"] for x in ls)

    chunks, cur = [], []
    for w in words:
        if norm(w["text"]) in stand:
            if cur:
                chunks.append(cur)
            chunks.append([w])
            cur = []
            continue
        if cur and (len(cur) >= hi or not fits(cur + [w])):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if len(cur) >= lo and re.search(r"[.!?,;:]$", w["text"]):
            chunks.append(cur)
            cur = []
    if cur:
        if len(cur) < lo and chunks and norm(chunks[-1][-1]["text"]) not in stand and len(chunks[-1]) + len(cur) <= hi and fits(chunks[-1] + cur):
            chunks[-1] = chunks[-1] + cur
        else:
            chunks.append(cur)
    # rebalance: avoid a 1-word chunk following a full one when splitting evenly fits
    out = []
    for c in chunks:
        if len(c) == 1 and out and norm(c[0]["text"]) not in stand and norm(out[-1][-1]["text"]) not in stand and len(out[-1]) >= 3:
            prev = out[-1]
            if fits(prev[-1:] + c) and not re.search(r"[.!?]$", prev[-1]["text"]):
                out[-1] = prev[:-1]
                c = prev[-1:] + c
        out.append(c)
    return out


def resolve_anchor(an: dict, ln: dict, sh: dict, sr: int, step: int) -> int:
    """Anchor -> frame, using measured word timings of the actual recording (never estimates)."""
    w = ln["words"]
    edge = an["edge"]
    if edge == "start":
        s = w[0]["start_sample"]
    elif edge == "end":
        s = w[-1]["end_sample"]
    elif edge == "after_pause":
        s = ln["end_sample"] + int((sh.get("after_pause_ms") or 0) * sr / 1000)
    elif edge == "word_start":
        s = w[an["word_index"]]["start_sample"]
    elif edge == "word_end":
        s = w[an["word_index"]]["end_sample"]
    else:
        raise StoryPipeError("BAD_ANCHOR", f"unknown anchor edge {edge}", stage="compile")
    return q(s, step) + int(an.get("offset_frames", 0))


def compile_timeline(plan: dict, utts: dict, aligns: dict, project) -> dict:
    fm, tm, cap, d = project.fmt, project.data["timing"], project.data["captions"], project.data["director"]
    sr, fps = fm["sample_rate"], fm["animation_fps"]
    if sr % fps:
        raise StoryPipeError("BAD_TIMEBASE", "sample_rate must be divisible by fps", stage="compile")
    step = sr // fps
    t = int(tm["lead_in_ms"] * sr / 1000)
    lines = []
    shots_src = plan["shots"]
    for i, sh in enumerate(shots_src):
        u, a = utts[sh["line_id"]], aligns[sh["line_id"]]
        start = t
        end = start + u["samples"]
        words = [dict(w, start_sample=w["start_sample"] + start, end_sample=w["end_sample"] + start) for w in a["words"]]
        cues = [dict(c, start_sample=c["start_sample"] + start, end_sample=c["end_sample"] + start) for c in a["mouth_cues"]]
        pause = sh.get("after_pause_ms")
        lines.append({"line_id": sh["line_id"], "shot_id": sh["shot_id"], "speaker": sh["speaker"], "text": u["text"],
                      "start_sample": start, "end_sample": end, "words": words, "mouth_cues": cues})
        gap = sh.get("after_pause_ms")
        if gap is None:
            gap = tm["default_pause_ms"]
        t = end + int(gap * sr / 1000)
    speech_end = lines[-1]["end_sample"]
    hold = int(tm.get("outro_hold_ms", 0) * sr / 1000)
    content_end = speech_end + hold
    total = content_end + int(tm["tail_black_ms"] * sr / 1000)
    total_frames = -(-total // step)
    total = total_frames * step
    shots = []
    for i, ln in enumerate(lines):
        sf_ = 0 if i == 0 else q(ln["start_sample"], step)
        ef = q(lines[i + 1]["start_sample"], step) if i + 1 < len(lines) else q(content_end, step)
        shots.append({"shot_id": ln["shot_id"], "line_id": ln["line_id"], "start_frame": sf_, "end_frame": max(ef, sf_ + 1)})
    black_from = shots[-1]["end_frame"]
    # captions
    captions = []
    for ln, sh in zip(lines, shots_src):
        cws = caption_words(ln["text"], ln["words"])
        punch = set()
        if sh.get("captions"):  # explicit word ranges from the plan (validated contiguous)
            chunks = []
            for c in sh["captions"]:
                ch = [w for w in cws if w["tok"][0] >= c["word_start"] and w["tok"][1] <= c["word_end"]]
                if not ch:
                    raise StoryPipeError("CAPTION_RANGE", f"{sh['shot_id']}: caption range {c} splits a written word", stage="compile")
                chunks.append(ch)
                if c.get("emphasis") == "punch":
                    punch.update(w["text"] for w in ch)
            if sum(len(c) for c in chunks) != len(cws):
                raise StoryPipeError("CAPTION_RANGE", f"{sh['shot_id']}: caption ranges do not cover all written words", stage="compile")
        else:
            chunks = chunk_words(cws, cap)
        for c in chunks:
            captions.append({"line_id": ln["line_id"], "words": [w["text"] for w in c],
                             "lines": wrap([w["text"] for w in c], cap["max_chars_per_line"]),
                             "start_sample": c[0]["start_sample"], "end_sample": c[-1]["end_sample"],
                             "punch": [w["text"] for w in c if w["text"] in punch]})
    hold_c = int(cap.get("hold_after_ms", 250) * sr / 1000)
    for i, c in enumerate(captions):
        nxt = captions[i + 1]["start_sample"] if i + 1 < len(captions) else total
        c["start_frame"] = q(c["start_sample"], step)
        end_s = min(c["end_sample"] + hold_c, nxt)
        c["end_frame"] = min(max(q(end_s, step), c["start_frame"] + 1), black_from)
        c["emphasis"] = [w for w in c["words"] if norm(w) in {norm(k) for k in cap.get("emphasis", {})} or w in c.pop("punch", [])]
    for i in range(len(captions) - 1):
        captions[i]["end_frame"] = min(captions[i]["end_frame"], captions[i + 1]["start_frame"])
    for c in captions:
        if c["end_frame"] <= c["start_frame"]:
            raise StoryPipeError("CAPTION_TOO_SHORT", f"caption {c['words']} has no visible frame", stage="compile")
    # speech-anchored events -> frame windows (resolved from measured word timings of the generated audio)
    events = []
    for ln, sh, ts in zip(lines, shots_src, shots):
        for ev in sh.get("events", []):
            a = resolve_anchor(ev["at"], ln, sh, sr, step)
            if ev.get("until"):
                b = resolve_anchor(ev["until"], ln, sh, sr, step)
            elif ev.get("duration_frames"):
                b = a + ev["duration_frames"]
            else:
                b = ts["end_frame"]
            a, b = max(a, ts["start_frame"]), min(max(b, a + 1), ts["end_frame"])
            row = {"shot_id": sh["shot_id"], "channel": ev["channel"], "target": ev.get("target"), "value": ev["value"],
                   "start_frame": a, "end_frame": b, "anchor": ev["at"]}
            if ev.get("intensity") is not None:
                row["intensity"] = ev["intensity"]
            for k in ("action", "index", "keys", "loop", "requested", "ease_frames", "end", "persist", "curve",
                      "contact_anchor", "contact_target", "target_xy", "tolerance_px", "kind",
                      "seat_local", "contact_role", "anchor", "sfx"):
                if ev.get(k) is not None:
                    row[k] = ev[k]
            events.append(row)
    # (0.4) cuts: several camera set-ups inside one line's shot, anchored to measured words
    cuts = []
    for ln, sh, ts in zip(lines, shots_src, shots):
        prev = ts["start_frame"]
        for i, c in enumerate(sh.get("cuts") or []):
            a = max(ts["start_frame"], min(resolve_anchor(c["at"], ln, sh, sr, step), ts["end_frame"] - 1))
            if a < prev:
                raise StoryPipeError("CUT_ORDER", f"{sh['shot_id']}: cut {i} starts before the previous set-up", stage="compile")
            cut_row = {"shot_id": sh["shot_id"], "index": i, "start_frame": a, "camera": c["camera"], "focus": c.get("focus"),
                       "id": c.get("id") or f"{sh['shot_id']}.c{i + 1}"}
            for k in ("background", "actors", "hide_actors", "props", "region_camera", "transition", "transition_ms"):
                if c.get(k) is not None:
                    cut_row[k] = c[k]
            cuts.append(cut_row)
            prev = a
    for e in events:
        if e["channel"] == "cut_to_black" and e["shot_id"] == shots[-1]["shot_id"]:
            black_from = min(black_from, e["start_frame"])
    # blinks (deterministic, sparse)
    from .presets import enabled
    auto_blink = enabled(project.data, "auto_blink")
    bl = d["blink"]
    no_blink = set(bl.get("skip_expressions", []))
    blinks = {}
    for sh, s in zip(shots_src, shots):
        for a in sh["actors"]:
            if not auto_blink or a["expression"] in no_blink or a["angle"] == "back":
                continue
            seed = int(hashlib.sha256(f"{sh['shot_id']}/{a['instance_id']}".encode()).hexdigest()[:8], 16)
            f = s["start_frame"] + bl.get("first_after_frames", 6) + seed % max(1, bl["interval_frames"] // 2)
            fr = []
            while f + bl["duration_frames"] <= s["end_frame"] - 2:
                fr.extend(range(f, f + bl["duration_frames"]))
                f += bl["interval_frames"] + seed % 7
            if fr:
                blinks[f"{sh['shot_id']}/{a['instance_id']}"] = fr
    tl = {"schema_version": "timeline-1.0", "episode_id": plan["episode_id"], "sample_rate": sr, "fps": fps,
          "samples_per_frame": step, "total_samples": total, "total_frames": total_frames, "speech_end_sample": speech_end,
          "black_from_frame": black_from, "events": events, **({"cuts": cuts} if cuts else {}), "lines": lines, "shots": shots, "captions": captions, "blinks": blinks,
          "plan_sha256": plan["plan_sha256"]}
    tl["timeline_sha256"] = sha_json(tl)
    return tl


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
    from .painted import clip_painted, key_parts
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
    from .painted import clip_painted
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
    from .rigmotion import motion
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


def frame_state(tl: dict, plan: dict, f: int) -> dict:
    """Resolve the visual state of frame f (pure function of timeline+plan)."""
    if f >= tl["black_from_frame"]:
        return {"frame": f, "black": True}
    si = next(i for i, s in enumerate(tl["shots"]) if s["start_frame"] <= f < s["end_frame"])
    sh, ts = plan["shots"][si], tl["shots"][si]
    step = tl["samples_per_frame"]
    center = f * step + step // 2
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
