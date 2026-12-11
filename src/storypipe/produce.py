"""Production orchestrator. Every stage/step runs inside Tracer.step -> <run>/trace.jsonl -> production_log.md.

Stages (in order): validate, plan, voice, align, compile, storyboard, render, mix, encode, verify, deliver, review,
provenance. 'until' stops after a stage (used by plan/voice/align/compile/preview commands).
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np

from . import __version__
from .align import align_line, aligner_identity, transcribe
from .audio import loudnorm, measure_loudness, read_mono, write_pcm16
from .buildinfo import engine_identity
from .compose import camera, compose_svg, screen_head_boxes, zoom_camera
from .director import load_substitutions, make_plan, required_asset_ids
from .episode import load_episode
from .errors import StoryPipeError
from .library import Library
from .project import PROJECT_FILE, Project
from .render import encode, layout_caption, render_frames, renderer_identity, verify_mp4
from .review import geometric_checks, key_frames, storyboard, transcript_check
from .timeline import compile_timeline, frame_state
from .trace import Tracer, render_markdown
from .util import file_record, load_json, save_json, sha_bytes, sha_file, sha_json, utc_now
from .voice import VoiceStage

STAGES = ["validate", "plan", "voice", "align", "compile", "storyboard", "render", "mix", "encode", "verify", "deliver",
          "review", "provenance"]


def run_fingerprint(project: Project, ep_path: Path, library: Library) -> tuple[str, dict]:
    p = project.data["paths"]
    inputs = {"episode": sha_file(ep_path), "project": sha_file(project.root / PROJECT_FILE),
              "library_manifest": sha_file(library.manifest_path),
              "library_index": sha_file(library.index_path) if library.index_path.is_file() else None,
              "voices": sha_file(project.file(p["voices"])) if p.get("voices") else None,
              "substitutions": sha_file(project.file(p["substitutions"])) if p.get("substitutions") else None}
    eng = engine_identity()
    return sha_json({"inputs": inputs, "engine": [eng["version"], eng["git_commit"]]})[:16], inputs


def _frame_png(cache: Path, key: str) -> Path:
    return cache / key[:2] / f"{key}.png"


class Production:
    def __init__(self, project_root, episode: Path, local_only=True, preview=False, argv=None):
        self.project = Project.load(project_root)
        self.ep_path = Path(episode).resolve()
        self.library = Library(self.project.path("library"), self.project)
        self.local_only = local_only
        self.preview = preview
        self.fp, self.input_hashes = run_fingerprint(self.project, self.ep_path, self.library)
        ep_raw = load_json(self.ep_path)
        self.ep_id = ep_raw.get("episode_id", self.ep_path.stem)
        self.run_dir = self.project.path("runs") / self.ep_id / (self.fp + ("-preview" if preview else ""))
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.tr = Tracer(self.run_dir / "trace.jsonl", run_id=f"{self.ep_id}/{self.run_dir.name}", root=self.project.root)
        self.argv = argv or ["storypipe"] + sys.argv[1:]
        self.cache = self.project.path("cache")
        fm = self.project.fmt
        self.W = fm["preview_width"] if preview else fm["width"]
        self.H = int(round(fm["height"] * self.W / fm["width"]))
        self.scale = self.W / fm["width"]
        self.state: dict = {}

    # ---------------------------------------------------------------- helpers
    def out(self, rel) -> Path:
        p = self.run_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def safe(self) -> dict:
        return self.project.data["safe_area"]

    # ---------------------------------------------------------------- stages
    def s_validate(self):
        with self.tr.step("validate", "library", Library.validate, inputs={"manifest": self.input_hashes["library_manifest"]}) as r:
            v = self.library.validate(self.project.data["canon"])
            r["result"] = {k: v[k] for k in ("status", "asset_count")}
            r["warnings"] = v.get("warnings", [])[:20]
            if v["status"] != "pass":
                raise StoryPipeError("LIBRARY_INVALID", "library validation failed", stage="validate", details=v["errors"][:50])
        with self.tr.step("validate", "episode", load_episode, inputs={"episode": file_record(self.ep_path, self.project.root)}) as r:
            ep, warns = load_episode(self.ep_path, self.project, self.library)
            r["warnings"] = warns
            r["result"] = {"episode_id": ep["episode_id"], "blocks": len(ep["blocks"]), "lines": sum(len(b["lines"]) for b in ep["blocks"])}
        self.state["episode"] = ep

    def s_plan(self):
        ep = self.state["episode"]
        with self.tr.step("plan", "director", make_plan, inputs={"episode": self.input_hashes["episode"],
                          "substitutions": self.input_hashes["substitutions"]}) as r:
            plan = make_plan(ep, self.project, self.library)
            p = self.out("plan.json")
            save_json(p, plan)
            r["outputs"] = [p]
            cov = plan["coverage"]
            r["result"] = {"shots": len(plan["shots"]), "status": plan["status"], "missing": len(cov["missing"]),
                           "substitutions_used": len(cov["substitutions_used"])}
            r["warnings"] = cov["warnings"] + [f"substitution {s['type']}:{s['requested']} -> {s.get('use')} ({s.get('reason', '')})"
                                               for s in cov["substitutions_used"]]
            if cov["missing"]:
                r["status"] = "failed"
                raise StoryPipeError("MISSING_COVERAGE", f"{len(cov['missing'])} missing item(s); add assets or explicit substitutions",
                                     stage="plan", details=cov["missing"])
            if any(s["type"] == "substitution" for s in cov["substitutions_used"]):
                r["reason"] = "fallback"
        with self.tr.step("plan", "preflight", "storypipe.preflight.preflight") as r:
            from .preflight import preflight
            pf = preflight(ep, self.project, self.library)
            p = self.out("preflight.json")
            save_json(p, pf)
            r["outputs"] = [p]
            r["result"] = {"counts": pf["counts"], "render_ready": pf["render_ready"], "final_ready": pf["final_ready"]}
            if not pf["final_ready"]:
                r["warnings"] = ["not final-ready: draft/substituted assets in use (preview/candidate output only)"]
        with self.tr.step("plan", "resolve_assets", required_asset_ids) as r:
            ids = required_asset_ids(plan, self.library)
            for aid in ids:
                self.library.resolve(aid)
            r["result"] = {"assets": len(ids)}
        self.state["plan"] = plan
        self.state["asset_ids"] = ids

    def s_voice(self):
        vs = VoiceStage(self.project, self.local_only, self.tr)
        utts = {}
        lines = {l["id"]: l for b in self.state["episode"]["blocks"] for l in b["lines"]}
        for sh in self.state["plan"]["shots"]:
            line = lines[sh["line_id"]]
            prof = self.state["episode"]["cast"][line["speaker"]]["voice_profile"]
            with self.tr.step("voice", line["id"], VoiceStage.line, inputs={"text": line["text"], "role": line["speaker"],
                              "performance": line.get("performance")}) as r:
                rec, reason = vs.line(dict(line, speaker=prof), self.out("voice"))
                rec["role"] = line["speaker"]
                r["reason"] = reason
                r["status"] = "cached" if reason == "cache_hit" else "ok"
                r["outputs"] = [Path(rec["wav"])]
                r["result"] = {k: rec[k] for k in ("provider", "voice", "lang", "speed", "duration_ms", "cache_key", "approval")}
            utts[line["id"]] = rec
        save_json(self.out("utterances.json"), {"schema_version": "1.0", "voices_sha256": vs.voices_sha, "utterances": utts})
        self.state["utts"] = utts

    def s_align(self):
        cfg = {"whisper_model": self.project.data["tools"].get("whisper_model", "small"), "rhubarb": self.project.tool("rhubarb"),
               "rhubarb_version": self.project.data["tools"].get("rhubarb_version"),
               "unmatched_words": self.project.data["timing"].get("unmatched_words", "fail"),
               "whisper_prompt": self.project.data["tools"].get("whisper_prompt", "none")}
        min_ratio = self.project.data["timing"].get("min_measured_word_ratio", 0.6)
        al = {}
        for lid, u in self.state["utts"].items():
            with self.tr.step("align", lid, align_line, inputs={"wav_sha256": u["wav_sha256"], "text": u["text"]},
                              params={"whisper_model": cfg["whisper_model"], "min_ratio": min_ratio}) as r:
                res, reason = align_line(u, cfg, self.cache / "align", min_ratio)
                r["reason"] = reason
                r["status"] = "cached" if reason == "cache_hit" else "ok"
                rep = res["report"]
                r["result"] = {"measured": f"{rep['measured']}/{rep['script_words']}", "heard": rep["recognised"],
                               "mouth_cues": len(res["mouth_cues"])}
                if rep["interpolated"]:
                    r["warnings"] = [f"interpolated word timing (not measured): {rep['interpolated']}"]
            al[lid] = res
        save_json(self.out("alignment.json"), {"schema_version": "1.0", "aligner": aligner_identity(cfg), "lines": al})
        self.state["aligns"] = al

    def s_compile(self):
        with self.tr.step("compile", "timeline", compile_timeline, inputs={"plan_sha256": self.state["plan"]["plan_sha256"]}) as r:
            tl = compile_timeline(self.state["plan"], self.state["utts"], self.state["aligns"], self.project)
            p = self.out("timeline.json")
            save_json(p, tl)
            r["outputs"] = [p]
            r["result"] = {"frames": tl["total_frames"], "seconds": round(tl["total_samples"] / tl["sample_rate"], 3),
                           "captions": len(tl["captions"]), "shots": len(tl["shots"])}
            secs = tl["total_samples"] / tl["sample_rate"]
            lo, hi = self.project.data["timing"].get("target_seconds", [0, 1e9])
            if not lo <= secs <= hi:
                r["warnings"] = [f"duration {secs:.2f}s outside target {lo}-{hi}s"]
        self.state["tl"] = tl

    def _jobs(self, frames: list[int]):
        tl, plan = self.state["tl"], self.state["plan"]
        fcache = self.cache / "frames"
        rid = renderer_identity(self.project)
        cams = self.state.setdefault("cams", {})
        jobs, meta, used = {}, {}, self.state.setdefault("used_assets", set())
        caps = self.project.data["captions"]
        for f in frames:
            st = frame_state(tl, plan, f)
            if st["black"]:
                key = sha_json({"black": True, "w": self.W, "h": self.H, "r": rid})
                jobs[f] = (str(_frame_png(fcache, key)), None, None, self.W, self.H)
                meta[f] = {"black": True}
                continue
            sh = plan["shots"][st["shot_index"]]
            if sh["shot_id"] not in cams:
                cams[sh["shot_id"]] = camera(sh, self.project, self.library)
            cam = cams[sh["shot_id"]]
            if st.get("zoom", 1.0) != 1.0:
                cam = zoom_camera(cam, st["zoom"], self.project.fmt["width"], self.project.fmt["height"])
            svg = compose_svg(sh, st, cam, self.project, self.library, used)
            cap = layout_caption(st["caption"], caps, self.safe()["caption_box"], self.scale) if st["caption"] else None
            key = sha_json({"svg": sha_bytes(svg), "cap": cap and {k: cap[k] for k in ("ops", "font", "stroke", "stroke_fill")},
                            "w": self.W, "h": self.H, "r": rid})
            png = _frame_png(fcache, key)
            png.parent.mkdir(parents=True, exist_ok=True)
            jobs[f] = (str(png), svg, cap, self.W, self.H)
            heads = screen_head_boxes(sh, cam, self.library, self.project.fmt["width"], self.project.fmt["height"])
            meta[f] = {"shot_id": sh["shot_id"], "caption_bbox": cap and cap["bbox"], "heads": heads, "camera": cam,
                       "focus_ids": [sh["focus"]], "state": {k: st[k] for k in ("actors",)},
                       "caption": st["caption"] and " ".join(st["caption"]["words"])}
        return jobs, meta

    def s_storyboard(self):
        tl = self.state["tl"]
        mids = [(s["start_frame"] + s["end_frame"] - 1) // 2 for s in tl["shots"]]
        with self.tr.step("storyboard", "render_mid_frames", render_frames, params={"frames": mids}) as r:
            jobs, meta = self._jobs(mids)
            n = render_frames(list(jobs.values()))
            r["reason"] = "cache_hit" if n == 0 else "cache_miss"
            r["result"] = {"rendered": n, "reused": len(jobs) - n}
        lines = {l["line_id"]: l["text"] for l in tl["lines"]}
        tiles = []
        for s, f, sh in zip(tl["shots"], mids, self.state["plan"]["shots"]):
            tiles.append((Path(jobs[f][0]), f"{s['shot_id']} {sh['camera']} f{s['start_frame']}-{s['end_frame'] - 1}\n{lines[s['line_id']]}"))
        with self.tr.step("storyboard", "contact_sheet", storyboard) as r:
            p = storyboard(tiles, self.out("review/storyboard.png"), title=f"{self.ep_id} storyboard (draft art, preview)")
            r["outputs"] = [p]
        self.state["storyboard"] = p

    def s_render(self):
        tl = self.state["tl"]
        all_jobs, all_meta = {}, {}
        fcache = self.cache / "frames"
        for s in tl["shots"]:
            fr = list(range(s["start_frame"], s["end_frame"]))
            with self.tr.step("render", s["shot_id"], render_frames, params={"frames": [fr[0], fr[-1]], "width": self.W}) as r:
                jobs, meta = self._jobs(fr)
                uniq = {j[0]: j for j in jobs.values()}
                n = render_frames(list(uniq.values()))
                r["reason"] = "cache_hit" if n == 0 else "cache_miss"
                r["status"] = "cached" if n == 0 else "ok"
                r["result"] = {"frames": len(fr), "unique_images": len(uniq), "rendered": n, "reused": len(uniq) - n,
                               "camera": self.state["cams"][s["shot_id"]]}
            all_jobs.update(jobs)
            all_meta.update(meta)
        tail = list(range(tl["black_from_frame"], tl["total_frames"]))
        if tail:
            with self.tr.step("render", "tail_black", render_frames, params={"frames": len(tail)}) as r:
                jobs, meta = self._jobs(tail)
                n = render_frames(list({j[0]: j for j in jobs.values()}.values()))
                r["reason"] = "cache_hit" if n == 0 else "cache_miss"
            all_jobs.update(jobs)
            all_meta.update(meta)
        frames = [Path(all_jobs[f][0]) for f in range(tl["total_frames"])]
        lst = self.out("frames.json")
        save_json(lst, {"frames": [str(p.relative_to(self.cache)) for p in frames], "width": self.W, "height": self.H})
        self.state["frames"] = frames
        self.state["frame_meta"] = all_meta

    def s_mix(self):
        tl, fm, ld = self.state["tl"], self.project.fmt, self.project.data["loudness"]
        inputs = {"timeline": tl["timeline_sha256"], "wavs": [u["wav_sha256"] for u in self.state["utts"].values()], "loud": ld}
        key = sha_json(inputs)
        out = self.out("audio/mix.wav")
        stamp = self.out("audio/mix.key")
        with self.tr.step("mix", "dialogue_mix_loudnorm", loudnorm, inputs={"key": key}, params=ld) as r:
            if out.is_file() and stamp.is_file() and stamp.read_text() == key:
                r["reason"], r["status"] = "cache_hit", "cached"
            else:
                bus = np.zeros(tl["total_samples"], dtype=np.float32)
                for ln in tl["lines"]:
                    a, sr = read_mono(Path(self.state["utts"][ln["line_id"]]["wav"]))
                    s = ln["start_sample"]
                    bus[s:s + len(a)] += a[: max(0, len(bus) - s)]
                dry = self.out("audio/dialogue_dry.wav")
                write_pcm16(dry, bus, fm["sample_rate"])
                tmp = self.out("audio/mix_norm.wav")
                st = loudnorm(dry, tmp, ld["target_lufs"], ld["true_peak_db"], ld["lra"], fm["sample_rate"], fm["audio_channels"])
                a, sr = read_mono(tmp)
                a = np.pad(a, (0, max(0, tl["total_samples"] - len(a))))[: tl["total_samples"]]
                write_pcm16(out, a, sr, channels=fm["audio_channels"])
                tmp.unlink()
                stamp.write_text(key)
                r["reason"] = "cache_miss"
            meas = measure_loudness(out)
            r["outputs"] = [out]
            r["result"] = meas
            if meas["integrated_lufs"] is not None and abs(meas["integrated_lufs"] - ld["target_lufs"]) > 1.0:
                r["warnings"] = [f"integrated loudness {meas['integrated_lufs']} LUFS off target"]
        self.state["mix"] = out
        self.state["loudness"] = meas

    def deliverable(self, ext):
        slug = self.project.data.get("deliverable_label", "preview_candidate")
        return self.out(f"deliver/{self.ep_id}_{slug}{'_540' if self.preview else ''}.{ext}")

    def s_encode(self):
        frames = self.state["frames"]
        key = sha_json({"frames": [p.name for p in frames], "audio": sha_file(self.state["mix"]), "enc": self.project.data["encode"],
                        "fmt": self.project.fmt, "w": self.W})
        out = self.deliverable("mp4")
        stamp = out.with_suffix(".key")
        with self.tr.step("encode", "h264_aac_faststart", encode, inputs={"key": key}, params=self.project.data["encode"]) as r:
            if out.is_file() and stamp.is_file() and stamp.read_text() == key:
                r["reason"], r["status"] = "cache_hit", "cached"
            else:
                info = encode(frames, self.state["mix"], out, self.project, self.W, self.H)
                stamp.write_text(key)
                r["reason"] = "cache_miss"
                r["result"] = {"command": " ".join(info["command"][:6]) + " ...", "frames_in": info["frames_in"]}
            r["outputs"] = [out]
        self.state["mp4"] = out

    def s_verify(self):
        tl, fm = self.state["tl"], self.project.fmt
        with self.tr.step("verify", "ffprobe_decode", verify_mp4) as r:
            v = verify_mp4(self.state["mp4"], {"width": self.W, "height": self.H, "fps": fm["delivery_fps"],
                                               "sample_rate": fm["sample_rate"], "duration_s": tl["total_samples"] / tl["sample_rate"]})
            r["result"] = {k: v[k] for k in ("width", "height", "fps", "duration_s", "status")}
            if v["status"] != "pass":
                r["warnings"] = [f"failed checks: {[k for k, ok in v['checks'].items() if not ok]}"]
        save_json(self.out("verify.json"), v)
        self.state["verify"] = v

    def s_deliver(self):
        tl = self.state["tl"]
        fps = tl["fps"]

        def ts(f):
            ms = int(round(f * 1000 / fps))
            return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
        with self.tr.step("deliver", "srt", "storypipe.produce.write_srt") as r:
            srt = self.deliverable("srt")
            blocks = [f"{i}\n{ts(c['start_frame'])} --> {ts(c['end_frame'])}\n" + "\n".join(c["lines"]) + "\n"
                      for i, c in enumerate(tl["captions"], 1)]
            srt.write_text("\n".join(blocks), encoding="utf-8")
            r["outputs"] = [srt]
        with self.tr.step("deliver", "thumbnail", "storypipe.produce.thumbnail") as r:
            emph = next((c for c in tl["captions"] if c["emphasis"]), tl["captions"][0])
            f = (emph["start_frame"] + emph["end_frame"] - 1) // 2
            th = self.deliverable("thumbnail.png")
            shutil.copyfile(self.state["frames"][f], th)
            r["outputs"] = [th]
            r["result"] = {"frame": f, "caption": " ".join(emph["words"])}
        self.state["srt"], self.state["thumb"] = srt, th

    def s_review(self):
        tl, plan, meta = self.state["tl"], self.state["plan"], self.state["frame_meta"]
        kf = key_frames(tl)
        with self.tr.step("review", "key_frames", key_frames) as r:
            out = []
            for k in kf:
                p = self.out(f"review/frames/{k['shot_id']}_{k['role']}_f{k['frame']:04d}.png")
                shutil.copyfile(self.state["frames"][k["frame"]], p)
                m = meta.get(k["frame"], {})
                out.append({**k, "path": str(p), "time_s": round(k["frame"] / tl["fps"], 3), "caption": m.get("caption"),
                            "camera": m.get("camera"), "head_boxes": m.get("heads"), "caption_bbox": m.get("caption_bbox")})
            r["outputs"] = [Path(o["path"]) for o in out]
        with self.tr.step("review", "contact_sheet", storyboard) as r:
            lines = {l["line_id"]: l["text"] for l in tl["lines"]}
            cs = storyboard([(Path(o["path"]), f"{o['shot_id']} {o['role']} f{o['frame']} t={o['time_s']}s\n{o['caption'] or '(no caption)'}")
                             for o in out], self.out("review/contact_sheet.png"), cols=6, width=220,
                            title=f"{self.ep_id} key frames (first/mid/last per shot) - draft art")
            r["outputs"] = [cs]
        with self.tr.step("review", "geometric_checks", geometric_checks) as r:
            checks = geometric_checks(tl, plan, meta, self.safe(), self.project.data["director"]["cameras"])
            r["result"] = {c["id"]: c["status"] for c in checks}
            r["warnings"] = [f"{c['id']}: {c['status']}" for c in checks if c["status"] != "pass"]
        with self.tr.step("review", "transcript_whisper", transcribe, params={"model": self.project.data["tools"].get("whisper_model", "small"),
                          "prompt": None}) as r:
            words = transcribe(self.state["mix"], self.project.data["tools"].get("whisper_model", "small"), prompt=None)
            heard = " ".join(w["word"] for w in words)
            script = " ".join(l["text"] for l in tl["lines"])
            tc = transcript_check(script, heard)
            tc["heard"] = heard
            r["result"] = {"wer": tc["wer"], "status": tc["status"]}
            if tc["status"] != "pass":
                r["warnings"] = [f"transcript WER {tc['wer']}: {tc['diffs'][:6]}"]
        checklist = [{"id": c["id"], "status": c["status"], "how": "automated"} for c in checks]
        checklist.append({"id": "transcript_matches_script", "status": tc["status"], "how": "automated (faster-whisper on final mix)"})
        checklist += [{"id": i, "status": "needs_visual_review", "how": "inspect frames/contact sheet"} for i in
                      self.project.data.get("review_checklist", [])]
        timings = [{"shot_id": s["shot_id"], "line_id": s["line_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"],
                    "start_s": round(s["start_frame"] / tl["fps"], 3), "end_s": round(s["end_frame"] / tl["fps"], 3)} for s in tl["shots"]]
        rev = {"schema_version": "1.0", "run": str(self.run_dir), "episode_id": self.ep_id, "status_label": "preview_candidate_unapproved",
               "video": str(self.state["mp4"]), "storyboard": str(self.state["storyboard"]), "contact_sheet": str(cs),
               "thumbnail": str(self.state["thumb"]), "srt": str(self.state["srt"]), "frames": out, "timings": timings,
               "captions": [{"text": " ".join(c["words"]), "start_s": round(c["start_frame"] / tl["fps"], 3),
                             "end_s": round(c["end_frame"] / tl["fps"], 3)} for c in tl["captions"]],
               "checks": checks, "transcript": tc, "checklist": checklist, "verify": self.state["verify"],
               "note": "Automated checks are geometric/structural only. Visual canon review must be done by a human or vision agent."}
        save_json(self.out("review.json"), rev)
        self.state["review"] = rev

    def s_provenance(self):
        eng = engine_identity()
        lib = self.library
        assets = []
        for aid in sorted(self.state.get("used_assets", set())):
            e = lib.get(aid)
            assets.append({"id": aid, "version": e["version"], "sha256": e["sha256"], "status": e["status"],
                           "source": e.get("source"), "approval": e.get("approval")})
        utts = self.state["utts"]
        man = {"schema_version": "1.0", "created_utc": utc_now(), "episode_id": self.ep_id, "run": self.run_dir.name,
               "label": "PREVIEW / CANDIDATE - draft art, candidate voices, not approved for publishing",
               "engine": eng, "command": self.argv, "inputs": self.input_hashes,
               "episode_file": file_record(self.ep_path, self.project.root),
               "plan_sha256": self.state["plan"]["plan_sha256"], "timeline_sha256": self.state["tl"]["timeline_sha256"],
               "coverage": self.state["plan"]["coverage"], "assets_used": assets,
               "voices": [{k: u[k] for k in ("line_id", "role", "provider", "voice", "lang", "speed", "model", "model_version",
                                             "package", "license", "approval", "cache_key", "wav_sha256", "cost")} for u in utts.values()],
               "aligner": load_json(self.run_dir / "alignment.json")["aligner"], "renderer": renderer_identity(self.project),
               "loudness": self.state["loudness"], "verify": {k: self.state["verify"][k] for k in ("status", "checks", "duration_s")},
               "outputs": [file_record(p, self.project.root) for p in (self.state["mp4"], self.state["srt"], self.state["thumb"],
                           self.state["storyboard"], Path(self.state["review"]["contact_sheet"]), self.run_dir / "timeline.json",
                           self.run_dir / "plan.json")],
               "publishing": "not published; no paid APIs used" if self.local_only else "not published"}
        with self.tr.step("provenance", "manifest", "storypipe.produce.provenance") as r:
            p = self.out("provenance.json")
            save_json(p, man)
            r["outputs"] = [p]
        return man

    # ---------------------------------------------------------------- driver
    def run(self, until: str | None = None) -> dict:
        eng = engine_identity()
        self.tr.emit(kind="run_start", command=self.argv, engine_full=eng, episode=str(self.ep_path), run_dir=str(self.run_dir),
                     local_only=self.local_only, preview=self.preview, inputs=self.input_hashes)
        stages = STAGES[: STAGES.index(until) + 1] if until else STAGES
        status, err = "ok", None
        try:
            for s in stages:
                getattr(self, f"s_{s}")()
        except StoryPipeError as e:
            status, err = "failed", e.as_dict()
        except Exception as e:  # recorded, then re-raised by caller as internal error
            status, err = "failed", {"code": "INTERNAL", "message": f"{type(e).__name__}: {e}"}
        self.tr.emit(kind="run_end", status=status, error=err, completed_stages=[s for s in stages][: len(stages)])
        log = self.run_dir / "production_log.md"
        log.write_text(render_markdown(invocation_events(self.tr.events)), encoding="utf-8")
        res = {"status": status, "run": str(self.run_dir), "trace": str(self.tr.path), "production_log": str(log),
               "until": until or "provenance", "error": err}
        if status == "ok" and "review" in self.state:
            r = self.state["review"]
            res.update(video=r["video"], storyboard=r["storyboard"], contact_sheet=r["contact_sheet"], thumbnail=r["thumbnail"],
                       srt=r["srt"], verify=self.state["verify"]["status"], transcript_wer=r["transcript"]["wer"],
                       duration_s=self.state["verify"]["duration_s"])
        elif status == "ok" and "storyboard" in self.state:
            res["storyboard"] = str(self.state["storyboard"])
        return res


def invocation_events(events: list[dict]) -> list[dict]:
    """Events of the last invocation in a trace (a trace file may hold several runs of the same fingerprint)."""
    idx = max((i for i, e in enumerate(events) if e.get("kind") == "run_start"), default=0)
    return events[idx:]
