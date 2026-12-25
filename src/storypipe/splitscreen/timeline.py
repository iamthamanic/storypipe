"""Compile a split-screen timeline from the source-time edit list and measured block alignments."""
from __future__ import annotations

import hashlib

from ..align import tokens
from ..errors import StoryPipeError
from ..timeline import caption_words, chunk_words, q, resolve_anchor, wrap
from ..util import sha_json
from .edit import crossfade_cfg, resolve_blocks, schedule, total_samples


def _line_token_spans(lines: list[dict]) -> list[tuple[int, int]]:
    spans, i = [], 0
    for ln in lines:
        n = len(tokens(ln["text"]))
        spans.append((i, i + n))
        i += n
    return spans


def compile_source_timeline(plan: dict, utts: dict, aligns: dict, project, episode: dict, placed: list[dict],
                            cfg: dict) -> dict:
    fm, cap, d = project.fmt, project.data["captions"], project.data["director"]
    sr, fps = fm["sample_rate"], fm["animation_fps"]
    if sr % fps:
        raise StoryPipeError("BAD_TIMEBASE", "sample_rate must be divisible by fps", stage="compile")
    step = sr // fps
    shots_src = plan["shots"]
    shots_by_line = {s["line_id"]: s for s in shots_src}
    lines_out = []
    for blk in placed:
        block_align = aligns[blk["id"]]
        block_lines = [next(ln for b in episode["blocks"] if b["id"] == blk["id"] for ln in b["lines"] if ln["id"] == lid)
                       for lid in blk["line_ids"]]
        spans = _line_token_spans(block_lines)
        words_all = block_align["words"]
        cues_all = block_align["mouth_cues"]
        ntok = sum(e - s for s, e in spans)
        if len(words_all) != ntok:
            raise StoryPipeError("ALIGN_BLOCK", f"{blk['id']}: aligned {len(words_all)} words, script has {ntok}", stage="compile")
        origin = blk["start_sample"]
        for ln, (a, b) in zip(block_lines, spans):
            ws = words_all[a:b]
            if not ws:
                raise StoryPipeError("ALIGN_BLOCK", f"{ln['id']}: no words", stage="compile")
            words = [dict(w, start_sample=w["start_sample"] + origin, end_sample=w["end_sample"] + origin) for w in ws]
            t0, t1 = words[0]["start_sample"], words[-1]["end_sample"]
            cues = [dict(c, start_sample=c["start_sample"] + origin, end_sample=c["end_sample"] + origin)
                    for c in cues_all if c["end_sample"] + origin > t0 and c["start_sample"] + origin < t1]
            sh = shots_by_line[ln["id"]]
            row = {"line_id": ln["id"], "shot_id": sh["shot_id"], "speaker": sh["speaker"],
                   "role": ln["speaker"], "text": ln["text"], "block_id": blk["id"],
                   "start_sample": t0, "end_sample": t1, "words": words, "mouth_cues": cues}
            turns = ln.get("speaker_turns") or sh.get("speaker_turns")
            if turns:
                resolved = []
                for t in turns:
                    a_i, b_i = int(t["word_start"]), int(t["word_end"])
                    if not (0 <= a_i < b_i <= len(words)):
                        raise StoryPipeError("SPEAKER_TURN", f"{ln['id']}: speaker turn word range {t} out of range", stage="compile")
                    resolved.append({"role": t["speaker"], "word_start": a_i, "word_end": b_i,
                                     "start_sample": words[a_i]["start_sample"], "end_sample": words[b_i - 1]["end_sample"]})
                row["speaker_turns"] = resolved
            lines_out.append(row)
    order = [s["line_id"] for s in shots_src]
    lines_out.sort(key=lambda ln: order.index(ln["line_id"]))
    speech_end = placed[-1]["start_sample"] + placed[-1]["samples"]
    total, total_frames = total_samples(placed, cfg["hold_ms"], sr, fps)
    shots = []
    for i, ln in enumerate(lines_out):
        sf_ = 0 if i == 0 else q(ln["start_sample"], step)
        if i + 1 < len(lines_out):
            ef = q(lines_out[i + 1]["start_sample"], step)
        else:
            ef = q(speech_end + int(cfg["hold_ms"] * sr / 1000), step)
        shots.append({"shot_id": ln["shot_id"], "line_id": ln["line_id"], "start_frame": sf_,
                      "end_frame": max(ef, sf_ + 1), "block_id": ln["block_id"]})
    black_from = shots[-1]["end_frame"]
    captions = []
    for ln in lines_out:
        sh = shots_by_line[ln["line_id"]]
        cws = caption_words(ln["text"], ln["words"])
        punch = set()
        if sh.get("captions"):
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
            captions.append({"line_id": ln["line_id"], "role": ln["role"], "words": [w["text"] for w in c],
                             "lines": wrap([w["text"] for w in c], cap["max_chars_per_line"]),
                             "start_sample": c[0]["start_sample"], "end_sample": c[-1]["end_sample"],
                             "punch": [w["text"] for w in c if w["text"] in punch]})
    hold_c = int(cap.get("hold_after_ms", 250) * sr / 1000)
    for i, c in enumerate(captions):
        nxt = captions[i + 1]["start_sample"] if i + 1 < len(captions) else total
        c["start_frame"] = q(c["start_sample"], step)
        end_s = min(c["end_sample"] + hold_c, nxt)
        c["end_frame"] = min(max(q(end_s, step), c["start_frame"] + 1), black_from)
        c["emphasis"] = [w for w in c["words"] if w in c.pop("punch", [])]
    for i in range(len(captions) - 1):
        captions[i]["end_frame"] = min(captions[i]["end_frame"], captions[i + 1]["start_frame"])
    events = []
    line_by_id = {ln["line_id"]: ln for ln in lines_out}
    shot_t = {s["shot_id"]: s for s in shots}
    for sh in shots_src:
        ln, ts = line_by_id[sh["line_id"]], shot_t[sh["shot_id"]]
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
            if ev["channel"] == "rhythm":
                hz = float(ev["value"])
                if hz <= 0:
                    raise StoryPipeError("RHYTHM", f"{sh['shot_id']}: rhythm value must be Hz > 0", stage="compile")
                period = max(1, int(round(fps / hz)))
                f0, f1 = row["start_frame"], row["end_frame"]
                peak = f0
                n = 0
                while peak < f1:
                    if ev.get("sfx"):
                        events.append({"shot_id": sh["shot_id"], "channel": "sfx", "target": None, "value": ev["sfx"],
                                       "start_frame": peak, "end_frame": min(f1, peak + 1), "anchor": ev["at"],
                                       "index": 1000 + n, "intensity": ev.get("intensity", 1.0)})
                    if ev.get("target"):
                        events.append({"shot_id": sh["shot_id"], "channel": "body", "target": ev["target"], "value": "bounce",
                                       "start_frame": peak, "end_frame": min(f1, peak + max(1, period // 3)),
                                       "anchor": ev["at"], "index": 2000 + n, "intensity": ev.get("intensity", 1.0)})
                    peak += period
                    n += 1
    cuts = []
    for sh in shots_src:
        ln, ts = line_by_id[sh["line_id"]], shot_t[sh["shot_id"]]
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
    source_blocks = []
    for b in placed:
        source_blocks.append({k: b[k] for k in ("id", "index", "source_in_s", "source_out_s", "duration_s",
                                                "start_sample", "samples", "crossfade_out", "crops", "line_ids")})
    tl = {"schema_version": "timeline-1.0", "episode_id": plan["episode_id"], "sample_rate": sr, "fps": fps,
          "samples_per_frame": step, "total_samples": total, "total_frames": total_frames, "speech_end_sample": speech_end,
          "black_from_frame": black_from, "events": events, **({"cuts": cuts} if cuts else {}),
          "lines": lines_out, "shots": shots, "captions": captions, "blinks": blinks,
          "plan_sha256": plan["plan_sha256"], "source_edit": {"blocks": source_blocks, **cfg}}
    tl["timeline_sha256"] = sha_json(tl)
    return tl


def block_at_sample(tl: dict, sample: int) -> dict:
    blocks = tl["source_edit"]["blocks"]
    for i, b in enumerate(blocks):
        end = b["start_sample"] + b["samples"]
        if sample < end or i + 1 == len(blocks):
            return b
    return blocks[-1]


def frame_source_state(tl: dict, f: int) -> dict:
    """Which source block(s) a frame shows, with crossfade weight toward the incoming block."""
    step = tl["samples_per_frame"]
    sample = f * step + step // 2
    blocks = tl["source_edit"]["blocks"]
    fps = tl["fps"]
    hold_from = tl["speech_end_sample"]
    if sample >= hold_from:
        b = blocks[-1]
        t_in = b["duration_s"] - 1.0 / fps
        return {"block": b, "t_in_block": max(0.0, t_in), "fade": 0.0, "prev": None, "hold": True}
    for i, b in enumerate(blocks):
        start, end = b["start_sample"], b["start_sample"] + b["samples"]
        xf = int(b.get("crossfade_out") or 0)
        if i + 1 < len(blocks) and xf and sample >= end - xf:
            nxt = blocks[i + 1]
            fade = (sample - (end - xf)) / max(1, xf)
            t_prev = (sample - b["start_sample"]) / tl["sample_rate"]
            t_next = (sample - nxt["start_sample"]) / tl["sample_rate"]
            return {"block": nxt, "t_in_block": max(0.0, t_next), "fade": fade,
                    "prev": {"block": b, "t_in_block": max(0.0, t_prev)}, "hold": False}
        if start <= sample < end:
            return {"block": b, "t_in_block": (sample - start) / tl["sample_rate"], "fade": 0.0, "prev": None, "hold": False}
    b = blocks[-1]
    return {"block": b, "t_in_block": b["duration_s"], "fade": 0.0, "prev": None, "hold": True}
