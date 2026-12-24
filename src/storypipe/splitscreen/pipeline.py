"""Production hooks. Imported only when the split-screen feature is active."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..align import tokens
from ..audio import loudnorm, measure_loudness, read_mono, write_pcm16
from ..errors import StoryPipeError
from ..timeline import frame_state
from ..util import save_json, sha_file, sha_json
from .captions import badge_style, layout_badge_caption
from .compose import render_split_frame
from .detect import cartoon_size
from .edit import (crossfade_cfg, mix_blocks, prepare_source_audio, resolve_blocks, schedule,
                   slice_block, write_stereo)
from .formatcheck import validate_format
from .layout import load_layout, region_of, scale_layout
from .source import load_media
from .timeline import compile_source_timeline, frame_source_state
from .video import prepare_frames


class RegionProject:
    """Project view whose format size is the cartoon region, so camera/compose stay unchanged."""

    def __init__(self, project, width: int, height: int):
        self._p = project
        self.fmt = {**project.fmt, "width": width, "height": height}
        self.data = project.data
        self.root = project.root

    def __getattr__(self, name):
        return getattr(self._p, name)


def region_project(project, layout: dict | None = None, canvas: tuple[int, int] | None = None):
    lay = layout or load_layout(project)
    top = region_of(lay, "cartoon")
    if canvas:
        return RegionProject(project, canvas[0], canvas[1])
    if top.get("canvas"):
        return RegionProject(project, int(top["canvas"][0]), int(top["canvas"][1]))
    return RegionProject(project, top["w"], top["h"])


def validate_feature(project, episode, library) -> dict:
    validate_format(project.fmt)
    layout = load_layout(project)
    edit = episode.get("source_edit")
    if not edit:
        raise StoryPipeError("EDIT_MISSING", "splitscreen production needs plan.source_edit", stage="validate")
    media_id = edit.get("media")
    if not media_id:
        raise StoryPipeError("EDIT_INVALID", "source_edit.media is required", stage="validate")
    entry, path = load_media(library, media_id)
    cfg = crossfade_cfg(project, edit)
    blocks = resolve_blocks(episode, edit, entry.get("probe") or {})
    return {"layout": layout, "edit": edit, "media": entry, "path": str(path), "cfg": cfg, "blocks": blocks}


def plan_passthrough(plan: dict, episode: dict, project) -> dict:
    plan = dict(plan)
    plan["source_edit"] = episode["source_edit"]
    plan["layout"] = load_layout(project)
    plan["plan_sha256"] = sha_json({k: v for k, v in plan.items() if k != "plan_sha256"})
    return plan


def voice_blocks(prod) -> None:
    ep = prod.state["episode"]
    feat = prod.state["splitscreen"]
    cache = prod.cache
    entry, path, audio, sr = prepare_source_audio(prod.library, prod.project, feat["edit"]["media"], cache)
    placed = schedule(feat["blocks"], sr, feat["cfg"]["crossfade_ms"])
    clips = []
    utts = {}
    voices, chars = {}, {}
    from ..registry import resolve_role_voice
    lang = ep.get("language") or "en"
    for role in ep["cast"]:
        if not any(l["speaker"] == role for b in ep["blocks"] for l in b["lines"]):
            continue
        rv = resolve_role_voice(ep, role, prod.registry)
        if rv["errors"]:
            raise StoryPipeError("VOICE_UNRESOLVED", "; ".join(rv["errors"]), stage="voice")
        v = prod.registry.voice(rv["voice_id"])
        voices[role] = v
        prod.tr.emit(kind="voice_use", role=role, language=lang, voice_id=v["voice_id"], voice_version=v["version"],
                     provider="source_edit", provider_voice=v.get("provider_voice"), approval=v["approval"]["status"],
                     source="source_media", voice_sha256=sha_json(v))
        if rv.get("character"):
            ch = prod.registry.character(rv["character"]["id"])
            chars[role] = {"character_id": ch["character_id"], "version": ch["version"], "approval": ch["approval"]["status"],
                           "rig": ch["rig"], "species": ch["species"], "sha256": sha_json(ch)}
    lines = {l["id"]: l for b in ep["blocks"] for l in b["lines"]}
    for blk in placed:
        clip = slice_block(audio, sr, blk)
        clips.append(clip)
        block_wav = prod.out(f"voice/block_{blk['id']}.wav")
        write_stereo(block_wav, clip, sr)
        mono = clip.mean(axis=1)
        text = " ".join(lines[lid]["text"] for lid in blk["line_ids"])
        rec_base = {"role": lines[blk["line_ids"][0]]["speaker"], "text": text, "spoken_text": text, "language": lang,
                    "provider": "source_edit", "voice_id": voices[lines[blk["line_ids"][0]]["speaker"]]["voice_id"],
                    "samples": int(len(mono)), "sample_rate": sr, "duration_ms": round(len(mono) * 1000 / sr, 1),
                    "source_media": feat["edit"]["media"], "source_sha256": entry["sha256"],
                    "source_in_s": blk["source_in_s"], "source_out_s": blk["source_out_s"],
                    "block_id": blk["id"], "channels": 2, "trimmed": False, "normalized": False}
        for lid in blk["line_ids"]:
            line = lines[lid]
            out = prod.out(f"voice/{lid}.wav")
            write_pcm16(out, mono, sr)  # alignment reads mono; mix uses the stereo block
            utts[lid] = {**rec_base, "line_id": lid, "role": line["speaker"], "text": line["text"],
                         "wav": str(out), "wav_sha256": sha_file(out), "block_wav": str(block_wav),
                         "block_sha256": sha_file(block_wav)}
        utts[f"block:{blk['id']}"] = {**rec_base, "line_id": f"block:{blk['id']}", "wav": str(prod.out(f"voice/block_{blk['id']}_mono.wav")),
                                      "block_wav": str(block_wav)}
        write_pcm16(Path(utts[f"block:{blk['id']}"]["wav"]), mono, sr)
        utts[f"block:{blk['id']}"]["wav_sha256"] = sha_file(Path(utts[f"block:{blk['id']}"]["wav"]))
    save_json(prod.out("utterances.json"), {"schema_version": "1.1", "language": lang, "source_edit": True,
                                            "voices": {r_: {"voice_id": v["voice_id"], "version": v["version"]} for r_, v in voices.items()},
                                            "utterances": {k: v for k, v in utts.items() if not k.startswith("block:")}})
    prod.state["utts"] = utts
    prod.state["voices"] = voices
    prod.state["characters"] = chars
    prod.state["source_audio"] = audio
    prod.state["source_clips"] = clips
    prod.state["placed_blocks"] = placed
    prod.state["source_entry"] = entry


def align_blocks(prod, align_line, cfg, acache, min_ratio) -> dict:
    al_lines, al_blocks = {}, {}
    ep = prod.state["episode"]
    lines = {l["id"]: l for b in ep["blocks"] for l in b["lines"]}
    for blk in prod.state["placed_blocks"]:
        u = prod.state["utts"][f"block:{blk['id']}"]
        with prod.tr.step("align", blk["id"], align_line, inputs={"wav_sha256": u["wav_sha256"], "text": u["text"]},
                          params={"whisper_model": cfg["whisper_model"], "min_ratio": min_ratio}) as r:
            res, reason = align_line(u, cfg, acache, min_ratio)
            r["reason"] = reason
            r["status"] = "cached" if reason == "cache_hit" else "ok"
            r["result"] = {"measured": f"{res['report']['measured']}/{res['report']['script_words']}",
                           "mouth_cues": len(res["mouth_cues"])}
        al_blocks[blk["id"]] = res
        # split block words back onto lines by token counts
        i = 0
        origin_cues = res["mouth_cues"]
        for lid in blk["line_ids"]:
            n = len(tokens(lines[lid]["text"]))
            ws = res["words"][i:i + n]
            i += n
            if len(ws) != n:
                raise StoryPipeError("ALIGN_BLOCK", f"{lid}: could not split block alignment", stage="align")
            t0, t1 = ws[0]["start_sample"], ws[-1]["end_sample"]
            # rebase line words to the line's own start so compile can add the block origin later? 
            # compile_source_timeline adds block origin to word samples, so keep samples relative to block start.
            cues = [c for c in origin_cues if c["end_sample"] > t0 and c["start_sample"] < t1]
            al_lines[lid] = {"line_id": lid, "words": ws, "mouth_cues": cues, "report": res["report"], "aligner": res.get("aligner")}
        if i != len(res["words"]):
            raise StoryPipeError("ALIGN_BLOCK", f"{blk['id']}: leftover aligned words", stage="align")
    save_json(prod.out("alignment.json"), {"schema_version": "1.0", "aligner": {"source_edit": True}, "lines": al_lines,
                                           "blocks": al_blocks})
    prod.state["aligns"] = al_lines
    prod.state["block_aligns"] = al_blocks
    return al_lines


def compile_feature(prod) -> dict:
    tl = compile_source_timeline(prod.state["plan"], prod.state["utts"], prod.state["block_aligns"],
                                 prod.project, prod.state["episode"], prod.state["placed_blocks"],
                                 prod.state["splitscreen"]["cfg"])
    return tl


def mix_feature(prod) -> None:
    tl, fm, ld = prod.state["tl"], prod.project.fmt, prod.project.data["loudness"]
    clips = prod.state["source_clips"]
    placed = prod.state["placed_blocks"]
    bus = mix_blocks(clips, placed, tl["total_samples"], prod.state["splitscreen"]["cfg"]["crossfade_curve"])
    sfx = [(e["value"], e["start_frame"], prod.library.get(e["value"])["sha256"], float(e.get("intensity", 1.0)))
           for e in tl.get("events", []) if e["channel"] == "sfx"]
    if sfx:
        fx = np.zeros(tl["total_samples"], dtype=np.float32)
        for aid, f0, _h, k in sfx:
            e, pth = prod.library.resolve(aid)
            a, sr = read_mono(pth)
            if sr != fm["sample_rate"]:
                raise StoryPipeError("BAD_SFX", f"{aid}: sample rate {sr} != {fm['sample_rate']}", stage="mix")
            g = (10 ** (float(e.get("gain_db", -12.0)) / 20.0)) * k
            s0 = f0 * tl["samples_per_frame"]
            n = max(0, min(len(a), len(fx) - s0))
            fx[s0:s0 + n] += g * a[:n]
        bus[:, 0] += fx
        bus[:, 1] += fx
    dry = prod.out("audio/dialogue_dry.wav")
    write_stereo(dry, bus, fm["sample_rate"])
    tmp = prod.out("audio/mix_norm.wav")
    loudnorm(dry, tmp, ld["target_lufs"], ld["true_peak_db"], ld["lra"], fm["sample_rate"], 2)
    mixed, sr = __import__("soundfile").read(str(tmp), dtype="float32", always_2d=True)
    if mixed.shape[1] == 1:
        mixed = np.repeat(mixed, 2, axis=1)
    if len(mixed) < tl["total_samples"]:
        mixed = np.pad(mixed, ((0, tl["total_samples"] - len(mixed)), (0, 0)))
    mixed = mixed[: tl["total_samples"], :2]
    out = prod.out("audio/mix.wav")
    write_stereo(out, mixed, sr)
    tmp.unlink(missing_ok=True)
    meas = measure_loudness(out)
    prod.state["mix"] = out
    prod.state["loudness"] = meas
    return meas


def _caption_for(prod, st, layout_scaled):
    if not st.get("caption"):
        return None
    caps = prod.project.data["captions"]
    role = st["caption"].get("role") or ""
    if badge_style(prod.project):
        return layout_badge_caption(st["caption"], caps, layout_scaled, prod.scale, role, prod.project)
    from ..render import layout_caption
    box = prod.safe()["caption_box"]
    return layout_caption(st["caption"], caps, box, prod.scale)


def render_feature_frames(prod, frames: list[int]) -> tuple[dict, dict]:
    from ..compose import compose_svg, frame_camera
    tl, plan = prod.state["tl"], prod.state["plan"]
    layout = scale_layout(load_layout(prod.project), prod.scale)
    top0 = region_of(layout, "cartoon")
    canvas = (int(top0["canvas"][0]), int(top0["canvas"][1])) if top0.get("canvas") else (top0["w"], top0["h"])
    rproj = region_project(prod.project, layout, canvas)
    fps = tl["fps"]
    entry, src_frames = prepare_frames(prod.library, prod.state["splitscreen"]["edit"]["media"], prod.cache, fps)
    cams = prod.state.setdefault("cams", {})
    jobs, meta = {}, {}
    fcache = prod.cache / "frames"
    svg_memo = {}

    def svg_at(f):
        if f in svg_memo:
            return svg_memo[f]
        st = frame_state(tl, plan, f)
        if st.get("black"):
            svg_memo[f] = (None, st)
            return svg_memo[f]
        sh0 = plan["shots"][st["shot_index"]]
        sh, cam = frame_camera(sh0, st, rproj, prod.library, cams, tl=tl, plan=plan)
        posed = {}
        svg = compose_svg(sh, st, cam, rproj, prod.library, prod.state.setdefault("used_assets", set()), posed_out=posed)
        painted = {iid: info.get("painted") for iid, info in posed.items() if info.get("painted")}
        if painted:
            st = {**st, "painted": painted}
        svg_memo[f] = (svg, st, sh, cam)
        return svg_memo[f]

    for f in frames:
        packed = svg_at(f)
        st = packed[1]
        src = frame_source_state(tl, f)
        cap = None if st.get("black") else _caption_for(prod, st, layout)
        prev = None
        prev_svg = None
        if src.get("prev"):
            # outgoing cartoon: last non-black frame of previous content
            pf = max(0, f - 1)
            prev_svg = svg_at(pf)[0]
            prev = {"svg": prev_svg, "block": src["prev"]["block"], "t_in_block": src["prev"]["t_in_block"]}
        sh = packed[2] if len(packed) > 2 else None
        region_cam = None
        cartoon_fade = 0.0
        prev_cartoon = None
        if sh and not st.get("black"):
            from ..compose import effective_shot
            es = effective_shot(sh, st)
            rc = es.get("region_camera") or sh.get("region_camera")
            if rc:
                from .camera import lerp_camera
                ts = tl["shots"][st["shot_index"]]
                span = max(1, ts["end_frame"] - ts["start_frame"] - 1)
                region_cam = lerp_camera(rc, st.get("shot_frame", 0) / span, canvas)
            # E8 cartoon crossfade at shot/cut start; duration does not change the timeline
            fade_ms = es.get("transition_ms")
            if fade_ms is None and (es.get("transition") == "crossfade" or sh.get("transition") == "crossfade"):
                fade_ms = (prod.project.data.get("source_edit") or {}).get("cartoon_crossfade_ms", 160)
            if fade_ms:
                nfade = max(1, int(round(int(fade_ms) * fps / 1000)))
                s0 = ts["start_frame"] if st.get("cut") is None else next(
                    c["start_frame"] for c in tl.get("cuts", []) if c["shot_id"] == sh["shot_id"] and c["index"] == st["cut"])
                if 0 <= f - s0 < nfade and f > 0:
                    cartoon_fade = (f - s0 + 1) / nfade
                    prev_cartoon = svg_at(f - 1)[0]
        overlays = []
        if st.get("overlays") and sh:
            from .fx import actor_anchor
            from PIL import Image
            for ev in st["overlays"]:
                aid = ev["value"] if str(ev["value"]).startswith(("overlay/", "prop/")) else f"overlay/{ev['value']}"
                if not prod.library.has(aid):
                    aid = f"prop/{ev['value']}/front" if prod.library.has(f"prop/{ev['value']}/front") else aid
                if not prod.library.has(aid):
                    continue
                _e, pth = prod.library.resolve(aid)
                xy = actor_anchor(effective_shot(sh, st), st, ev.get("target") or sh["actors"][0]["instance_id"],
                                  ev.get("anchor") or "hip", canvas[0], canvas[1], prod.library)
                if xy:
                    overlays.append({"image": Image.open(pth), "xy": xy, "scale": 1.0})
        shimmer = None
        if st.get("shimmer"):
            ev = st["shimmer"][0]
            shimmer = min(1.0, max(0.0, (f - ev["start_frame"]) / max(1, ev["end_frame"] - ev["start_frame"])))
        key = sha_json({"split": True, "svg": None if packed[0] is None else __import__("hashlib").sha256(packed[0]).hexdigest(),
                        "src": [src["block"]["id"], round(src["t_in_block"], 4), round(src["fade"], 4)],
                        "cap": cap, "layout": layout, "media": entry["sha256"], "w": prod.W, "h": prod.H,
                        "cam": region_cam, "cf": round(cartoon_fade, 4), "sh": shimmer, "ov": len(overlays)})
        png = fcache / key[:2] / f"{key}.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        job = {"out": str(png), "svg": packed[0], "cap": cap, "layout": layout, "frames": src_frames,
               "block": src["block"], "t_in_block": src["t_in_block"], "fps": fps, "fade": src["fade"], "prev": prev,
               "canvas": canvas, "region_cam": region_cam, "cartoon_fade": cartoon_fade, "prev_cartoon_svg": prev_cartoon,
               "overlays": overlays, "shimmer": shimmer}
        if not png.is_file():
            render_split_frame(job)
        jobs[f] = (str(png), packed[0], cap, prod.W, prod.H)
        meta[f] = {"shot_id": st.get("shot_id"), "caption": st.get("caption") and " ".join(st["caption"]["words"]),
                   "caption_bbox": cap and cap.get("bbox"), "source_block": src["block"]["id"],
                   "source_t": round(src["block"]["source_in_s"] + src["t_in_block"], 4),
                   "layout": layout["id"], "frame_w": prod.W, "frame_h": prod.H, "black": bool(st.get("black"))}
    return jobs, meta
