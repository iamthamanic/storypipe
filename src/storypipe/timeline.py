"""Timeline compiler: one 48 kHz sample clock; frames are half-open [start, end) at the animation fps.

Everything visual (shots, captions, mouths, blinks, effects) derives from aligned audio samples; nothing from guesses.
"""
from __future__ import annotations

import hashlib
import re

from .align import norm, tokens
from .errors import StoryPipeError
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
            events.append({"shot_id": sh["shot_id"], "channel": ev["channel"], "target": ev.get("target"), "value": ev["value"],
                           "start_frame": a, "end_frame": b, "anchor": ev["at"]})
    for e in events:
        if e["channel"] == "cut_to_black" and e["shot_id"] == shots[-1]["shot_id"]:
            black_from = min(black_from, e["start_frame"])
    # blinks (deterministic, sparse)
    bl = d["blink"]
    no_blink = set(bl.get("skip_expressions", []))
    blinks = {}
    for sh, s in zip(shots_src, shots):
        for a in sh["actors"]:
            if a["expression"] in no_blink or a["angle"] == "back":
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
          "black_from_frame": black_from, "events": events, "lines": lines, "shots": shots, "captions": captions, "blinks": blinks,
          "plan_sha256": plan["plan_sha256"]}
    tl["timeline_sha256"] = sha_json(tl)
    return tl


def frame_state(tl: dict, plan: dict, f: int) -> dict:
    """Resolve the visual state of frame f (pure function of timeline+plan)."""
    if f >= tl["black_from_frame"]:
        return {"frame": f, "black": True}
    si = next(i for i, s in enumerate(tl["shots"]) if s["start_frame"] <= f < s["end_frame"])
    sh, ts = plan["shots"][si], tl["shots"][si]
    step = tl["samples_per_frame"]
    center = f * step + step // 2
    active = [e for e in tl.get("events", []) if e["shot_id"] == sh["shot_id"] and e["start_frame"] <= f < e["end_frame"]]
    if any(e["channel"] == "cut_to_black" for e in active):
        return {"frame": f, "black": True}
    actors = []
    for a in sh["actors"]:
        vis = "X"
        for ln in tl["lines"]:
            if ln["speaker"] == a["instance_id"] and ln["start_sample"] <= center < ln["end_sample"] and ln["shot_id"] == sh["shot_id"]:
                for c in ln["mouth_cues"]:
                    if c["start_sample"] <= center < c["end_sample"]:
                        vis = c["viseme"]
                        break
        blink = f in set(tl["blinks"].get(f"{sh['shot_id']}/{a['instance_id']}", []))
        eyes = a["expression"]
        for e in active:
            if e["channel"] == "expression" and e["target"] == a["instance_id"]:
                eyes = e["value"]
        actors.append({"instance_id": a["instance_id"], "viseme": vis, "eyes": "blink" if blink and eyes == a["expression"] else eyes})
    cap = next((c for c in tl["captions"] if c["start_frame"] <= f < c["end_frame"]), None)
    zoom = 1.0
    for e in active:
        if e["channel"] == "camera_zoom":
            zoom = float(e["value"])
    return {"frame": f, "black": False, "shot_index": si, "shot_id": sh["shot_id"], "shot_frame": f - ts["start_frame"],
            "actors": actors, "caption": cap, "zoom": zoom,
            "effects": [e["value"] for e in active if e["channel"] == "effect"]}
