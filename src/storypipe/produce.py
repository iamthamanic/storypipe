"""Production orchestrator. Every stage runs inside a Tracer span, every step inside Tracer.step -> <run>/trace.jsonl.

Runs are immutable: each execution gets a fresh run directory runs/<episode>/<run_id>/ (never reused or overwritten).
production_id is stable across reruns of the same episode production (project + episode + language + preview).
Each run snapshots its inputs (inputs/), records its environment (environment.json), and ends with
production_report.md, run_manifest.json (hash of every file) and a Production ZIP (deliver/*_production_bundle.zip).

Stages (in order): validate, plan, voice, align, compile, storyboard, render, mix, encode, verify, deliver, review,
provenance. 'until' stops after a stage (used by plan/voice/align/compile/preview commands).
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import __version__
from .align import WHISPER_COMPUTE_TYPE, WHISPER_DECODING, WHISPER_THREADS, align_line, aligner_identity, transcribe
from .audio import loudnorm, measure_loudness, read_mono, write_pcm16
from .buildinfo import engine_identity
from .compose import camera, compose_svg, frame_camera, post_ops, screen_body_boxes, screen_head_boxes, zoom_camera
from .director import load_substitutions, make_plan, required_asset_ids
from .episode import load_episode
from .errors import StoryPipeError
from .library import Library
from .project import PROJECT_FILE, Project
from .render import busyness, encode, layout_caption, render_frames, renderer_identity, verify_mp4
from .review import geometric_checks, key_frames, storyboard, transcript_check
from .timeline import compile_timeline, frame_state
from .registry import Registry, resolve_role_voice
from .trace import Tracer, _usage, render_markdown
from .util import file_record, load_json, save_json, sha_bytes, sha_file, sha_json, utc_now
from .voice import VoiceEngine

STAGES = ["validate", "plan", "voice", "align", "compile", "storyboard", "render", "mix", "encode", "verify", "deliver",
          "review", "provenance"]


def registry_files(project: Project) -> list[Path]:
    reg = project.opt_path("registry", "registry")
    out = []
    for kind in ("characters", "voices"):
        d = project.snap_dir(reg / kind)
        if d.is_dir():
            out += sorted(d.glob("*.json"))
    return out


def run_fingerprint(project: Project, ep_path: Path, library: Library, lang: str | None = None) -> tuple[str, dict]:
    p = project.data["paths"]
    regf = registry_files(project)
    inputs = {"episode": sha_file(ep_path), "project": sha_file(project.file(PROJECT_FILE)),
              "library_manifest": sha_file(library.manifest_path),
              "library_index": sha_file(library.index_path) if library.index_path.is_file() else None,
              "registry": sha_json({f.parent.name + "/" + f.name: sha_file(f) for f in regf}) if regf else None,
              "substitutions": sha_file(project.file(p["substitutions"])) if p.get("substitutions") else None,
              "language": lang}
    eng = engine_identity()
    return sha_json({"inputs": inputs, "engine": [eng["version"], eng["git_commit"]]})[:16], inputs


def production_id(project: Project, ep_id: str, lang: str, preview: bool) -> str:
    h = sha_json([project.data["name"], ep_id, lang, bool(preview)])[:8]
    return f"{ep_id}.{lang}{'.preview' if preview else ''}.{h}"


def new_run_id() -> str:
    return "R" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


VISIBILITY_VERSION = "vis-0.8"  # bump when the visibility / on-target method changes (invalidates the QA cache)

FRAME_META_COORDS = {
    "landmarks": "world px of the project design space (format width x height, y down) before camera; hands carry [x, y, rot_deg]; joint:name = pivot; joint_tip:name = distal child pivot (or short offset)",
    "landmarks_screen": "landmarks through the frame camera (zoom/translate, tilt, low/high warp), in output px of this run",
    "caption_bbox": "laid-out caption glyph box in design-space px (same space as heads for geometric_checks)",
    "caption_bbox_screen": "caption_bbox scaled to this run's output resolution (delivery overlay / crop sheets)",
    "part_variants": "<actor> -> {part: variant} actually swapped this frame (bend_drawings / pose parts)",
    "joint_angles": "<actor>:<joint> -> {rot,dx,dy,sx,sy} channels applied this frame",
    "hands / props / bodies / heads": "screen boxes [x0, y0, x1, y1]; props from the drawn prop placement",
    "prop_states": "per prop: mode, grip_world, rot_deg, scale, box_world, box_screen, actor/anchor/grip when held",
    "hand_shapes": "<actor>:<hand> -> hand glyph shown in this frame (pose or hand event)",
    "planted": "<actor> -> foot planted by the walk drawing shown (rig cycles.walk.plant)",
}


def _frame_png(cache: Path, key: str) -> Path:
    return cache / key[:2] / f"{key}.png"


class Production:
    def __init__(self, project_root, episode: Path, local_only=True, preview=False, argv=None, lang: str | None = None,
                 allow_remote=False, snapshot=None, cache_override=None, force_shots=(), force_stages=(), lineage=None,
                 seed_parent: Path | None = None, skip_stages: tuple | list | None = None, review_profile: str = "final",
                 mode: str | None = None):
        self.project = Project.load(project_root, snapshot=snapshot)
        self.ep_path = Path(episode).resolve()
        self.library = Library(self.project.path("library"), self.project)
        self.local_only = local_only
        self.allow_remote = allow_remote and not local_only
        self.preview = preview
        ep_raw = load_json(self.ep_path)
        self.ep_id = ep_raw.get("episode_id", self.ep_path.stem)
        from .localize import base_language
        self.base_lang = base_language(ep_raw)
        self.lang = lang or self.base_lang
        self.fp, self.input_hashes = run_fingerprint(self.project, self.ep_path, self.library, self.lang)
        self.production_id = production_id(self.project, self.ep_id, self.lang, preview)
        self.run_id = new_run_id()
        self.run_dir = self.project.path("runs") / self.ep_id / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=False)  # immutable runs: never reuse a directory
        self.tr = Tracer(self.run_dir / "trace.jsonl", run_id=self.run_id, root=self.project.root, production_id=self.production_id)
        from .redact import redact
        self.argv = redact(list(argv or ["storypipe"] + sys.argv[1:]))
        self.cache = Path(cache_override) if cache_override else self.project.path("cache")
        self.force_shots = set(force_shots or ())
        self.force_stages = set(force_stages or ())
        self.lineage = lineage
        self.seed_parent = Path(seed_parent).resolve() if seed_parent else None
        self.skip_stages = set(skip_stages or ())
        self.registry = Registry(self.project)
        fm = self.project.fmt
        self.W = fm["preview_width"] if preview else fm["width"]
        self.H = int(round(fm["height"] * self.W / fm["width"]))
        self.scale = self.W / fm["width"]
        self.state: dict = {}
        self.skipped_checks: list[dict] = []
        from .modes import resolve_mode
        self.cli_mode = mode
        self.mode_info = resolve_mode(self.project, episode=ep_raw, cli_mode=mode)
        self.mode = self.mode_info["mode"]
        self.splitscreen = self.mode == "splitscreen"
        if review_profile not in ("final", "draft"):
            raise StoryPipeError("BAD_PROFILE", f"review profile must be final or draft, got {review_profile!r}")
        self.review_profile = review_profile  # (0.8) draft: skip the slow QA (visibility counterfactual, Whisper); never final

    # ---------------------------------------------------------------- helpers
    def out(self, rel) -> Path:
        p = self.run_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def safe(self) -> dict:
        return self.project.data["safe_area"]

    # ---------------------------------------------------------------- stages
    def s_validate(self):
        from .splitscreen.formatcheck import validate_format
        validate_format(self.project.fmt)
        with self.tr.step("validate", "library", Library.validate, inputs={"manifest": self.input_hashes["library_manifest"]}) as r:
            v = self.library.validate(self.project.data["canon"])
            r["result"] = {k: v[k] for k in ("status", "asset_count")}
            r["warnings"] = v.get("warnings", [])[:20]
            if v["status"] != "pass":
                raise StoryPipeError("LIBRARY_INVALID", "library validation failed", stage="validate", details=v["errors"][:50])
        with self.tr.step("validate", "episode", load_episode, inputs={"episode": file_record(self.ep_path, self.project.root)}) as r:
            ep, warns = load_episode(self.ep_path, self.project, self.library, lang=self.lang)
            r["warnings"] = warns
            r["params"] = {"language": self.lang, "base_language": self.base_lang}
            r["result"] = {"episode_id": ep["episode_id"], "language": ep.get("language") or "en", "localized": bool(ep.get("localized_from")),
                           "blocks": len(ep["blocks"]), "lines": sum(len(b["lines"]) for b in ep["blocks"])}
        self.state["episode"] = ep
        from .modes import resolve_mode
        self.mode_info = resolve_mode(self.project, episode=ep, cli_mode=self.cli_mode, strict_requirements=True)
        self.mode = self.mode_info["mode"]
        self.splitscreen = self.mode == "splitscreen"
        if self.splitscreen:
            from .splitscreen.pipeline import validate_feature
            self.state["splitscreen"] = validate_feature(self.project, ep, self.library)

    def s_plan(self):
        ep = self.state["episode"]
        with self.tr.step("plan", "director", make_plan, inputs={"episode": self.input_hashes["episode"],
                          "substitutions": self.input_hashes["substitutions"]}) as r:
            plan = make_plan(ep, self.project, self.library)
            if self.splitscreen:
                from .splitscreen.pipeline import plan_passthrough
                plan = plan_passthrough(plan, ep, self.project)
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
            for s_ in cov["substitutions_used"]:
                self.tr.emit(kind="fallback", what=f"{s_['type']}:{s_['requested']}", used=s_.get("use"), reason=s_.get("reason"),
                             explicit=True, source_of_rule="series substitutions file")
        with self.tr.step("plan", "action_coverage_planned", "storypipe.coverage.planned_coverage") as r:
            from .coverage import planned_coverage
            ac = planned_coverage(ep, plan)
            p_ = self.out("action_coverage_planned.json")
            save_json(p_, ac)
            r["outputs"] = [p_]
            r["result"] = {"counts": ac["counts"], "status": ac["status"], "uncovered_direction_blocks": len(ac["uncovered_direction_text"])}
            r["warnings"] = ac["blocking"] + [f"direction text without actions: block {u['block']}" for u in ac["uncovered_direction_text"]]
            self.state["action_coverage"] = ac
            n_ev = sum(len(s.get("events", [])) for s in plan["shots"])
            self.tr.emit(kind="action_coverage", stage="plan", status=ac["status"], counts=ac["counts"], events=n_ev,
                         uncovered_direction_blocks=[u["block"] for u in ac["uncovered_direction_text"]])
        with self.tr.step("plan", "preflight", "storypipe.preflight.preflight") as r:
            from .preflight import preflight
            pf = preflight(ep, self.project, self.library, self.local_only, self.allow_remote, mode=self.cli_mode)
            p = self.out("preflight.json")
            save_json(p, pf)
            r["outputs"] = [p]
            r["result"] = {"counts": pf["counts"], "render_ready": pf["render_ready"], "final_ready": pf["final_ready"]}
            for row in pf["items"]:
                if row["kind"] == "voice":
                    self.tr.qa(f"preflight.{row['requirement']}", row["status"], reason=row.get("reason"), voice_id=row.get("voice_id"))
            if not pf["render_ready"]:
                r["status"] = "failed"
                raise StoryPipeError("PREFLIGHT_BLOCKED", f"preflight blocked: {len(pf['blocking'])} item(s)", stage="plan",
                                     details=pf["blocking"] + pf.get("blocked_voices", []))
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
        if self.splitscreen:
            from .splitscreen.pipeline import voice_blocks
            with self.tr.step("voice", "source_edit", voice_blocks) as r:
                voice_blocks(self)
                r["result"] = {"blocks": len(self.state["placed_blocks"]), "lines": len([k for k in self.state["utts"] if not str(k).startswith("block:")]),
                               "source_sha256": self.state["source_entry"]["sha256"]}
            return
        ve = VoiceEngine(self.project, self.local_only, self.allow_remote, self.tr, self.registry, force="voice" in self.force_stages,
                         cache_root=self.cache)
        ep = self.state["episode"]
        lang = ep.get("language") or "en"
        voices, chars = {}, {}
        for role in ep["cast"]:
            rv = resolve_role_voice(ep, role, self.registry)
            if not any(l["speaker"] == role for b in ep["blocks"] for l in b["lines"]):
                continue
            if rv["errors"]:
                raise StoryPipeError("VOICE_UNRESOLVED", "; ".join(rv["errors"]), stage="voice")
            v = self.registry.voice(rv["voice_id"])
            voices[role] = v
            self.tr.emit(kind="voice_use", role=role, language=lang, voice_id=v["voice_id"], voice_version=v["version"],
                         provider=v["provider"], provider_voice=v.get("provider_voice"), approval=v["approval"]["status"],
                         source=rv["source"], voice_sha256=sha_json(v))
            if rv.get("character"):
                ch = self.registry.character(rv["character"]["id"])
                chars[role] = {"character_id": ch["character_id"], "version": ch["version"], "approval": ch["approval"]["status"],
                               "rig": ch["rig"], "species": ch["species"], "sha256": sha_json(ch)}
                self.tr.emit(kind="character_use", role=role, **chars[role])
        utts = {}
        lines = {l["id"]: l for b in ep["blocks"] for l in b["lines"]}
        for sh in self.state["plan"]["shots"]:
            line = lines[sh["line_id"]]
            v = voices[line["speaker"]]
            with self.tr.step("voice", line["id"], VoiceEngine.line, inputs={"text": line["text"], "role": line["speaker"],
                              "performance": line.get("performance"), "voice_id": v["voice_id"], "language": lang}) as r:
                for attempt in range(2):
                    try:
                        rec, reason = ve.line(line, v, lang, self.out("voice"))
                        break
                    except StoryPipeError as e:
                        if not e.retryable or attempt:
                            raise
                        self.tr.emit(kind="retry", stage="voice", step=line["id"], attempt=attempt + 1, error=e.as_dict())
                r["reason"] = reason
                r["status"] = "cached" if reason == "cache_hit" else "ok"
                r["outputs"] = [Path(rec["wav"])]
                r["params"] = {"provider": rec["provider"], "voice": rec["voice"], "speed": rec["speed"], "lang": rec["lang"],
                               "model_version": rec["model_version"], "seed": None, "voice_id": rec["voice_id"]}
                r["result"] = {k: rec[k] for k in ("provider", "voice_id", "voice", "lang", "speed", "duration_ms", "cache_key", "approval", "cost")}
            utts[line["id"]] = rec
        save_json(self.out("utterances.json"), {"schema_version": "1.1", "language": lang,
                                                 "voices": {r_: {"voice_id": v["voice_id"], "version": v["version"]} for r_, v in voices.items()},
                                                 "utterances": utts})
        self.state["utts"] = utts
        self.state["voices"] = voices
        self.state["characters"] = chars

    def s_align(self):
        cfg = {"whisper_model": self.project.data["tools"].get("whisper_model", "small"), "rhubarb": self.project.tool("rhubarb"),
               "rhubarb_version": self.project.data["tools"].get("rhubarb_version"),
               "unmatched_words": self.project.data["timing"].get("unmatched_words", "fail"),
               "whisper_prompt": self.project.data["tools"].get("whisper_prompt", "none")}
        min_ratio = self.project.data["timing"].get("min_measured_word_ratio", 0.6)
        al = {}
        acache = self.run_dir / "_forced_align_cache" if "align" in self.force_stages else self.cache / "align"
        self.tr.emit(kind="model_use", purpose="word timing + visemes", **aligner_identity(cfg))
        if self.splitscreen:
            from .splitscreen.pipeline import align_blocks
            align_blocks(self, align_line, cfg, acache, min_ratio)
            return
        for lid, u in self.state["utts"].items():
            with self.tr.step("align", lid, align_line, inputs={"wav_sha256": u["wav_sha256"], "text": u["text"]},
                              params={"whisper_model": cfg["whisper_model"], "min_ratio": min_ratio}) as r:
                res, reason = align_line(u, cfg, acache, min_ratio)
                if "align" in self.force_stages:
                    reason = "forced"
                r["reason"] = reason
                r["status"] = "cached" if reason == "cache_hit" else "ok"
                rep = res["report"]
                r["result"] = {"measured": f"{rep['measured']}/{rep['script_words']}", "heard": rep["recognised"],
                               "mouth_cues": len(res["mouth_cues"])}
                if rep["interpolated"]:
                    r["warnings"] = [f"interpolated word timing (not measured): {rep['interpolated']}"]
                for w in rep.get("numeral_split") or []:
                    self.tr.emit(kind="correction", stage="align", step=lid, what="numeral normalised", word=w,
                                 detail="recognised numeral spelled out; its measured span split evenly across the words")
            al[lid] = res
        save_json(self.out("alignment.json"), {"schema_version": "1.0", "aligner": aligner_identity(cfg), "lines": al})
        self.state["aligns"] = al

    def s_compile(self):
        with self.tr.step("compile", "timeline", compile_timeline, inputs={"plan_sha256": self.state["plan"]["plan_sha256"]}) as r:
            if self.splitscreen:
                from .splitscreen.pipeline import compile_feature
                tl = compile_feature(self)
            else:
                tl = compile_timeline(self.state["plan"], self.state["utts"], self.state["aligns"], self.project)
            p = self.out("timeline.json")
            save_json(p, tl)
            r["outputs"] = [p]
            r["result"] = {"frames": tl["total_frames"], "seconds": round(tl["total_samples"] / tl["sample_rate"], 3),
                           "captions": len(tl["captions"]), "shots": len(tl["shots"])}
            r["result"]["shot_frames"] = {s_["shot_id"]: [s_["start_frame"], s_["end_frame"]] for s_ in tl["shots"]}
            for ev in tl.get("events", []):
                self.tr.emit(kind="animation_event", shot_id=ev.get("shot_id"), channel=ev.get("channel"), value=ev.get("value"),
                             start_frame=ev.get("start_frame"), end_frame=ev.get("end_frame"))
            secs = tl["total_samples"] / tl["sample_rate"]
            lo, hi = self.project.data["timing"].get("target_seconds", [0, 1e9])
            if not lo <= secs <= hi:
                r["warnings"] = [f"duration {secs:.2f}s outside target {lo}-{hi}s"]
        self.state["tl"] = tl

    def _event_visibility(self, threshold: float = 0.004, actor_threshold: float = 0.005) -> dict:
        """(0.3) For every visual event (and line-level pose) compare the composed frame with and without it at up to three
        sample frames inside its window (low-res raster, no captions). visible = changed-pixel ratio above threshold."""
        import io
        import cairosvg
        import numpy as np
        from PIL import Image
        import time
        from .compose import screen_body_boxes, screen_head_boxes
        from .coverage import ON_TARGET_MIN, VISUAL_CHANNELS, exclusive_on_target_share, figure_on_target_share, figure_states
        ACTOR_CHANNELS = {"expression", "look", "clip", "hand", "pose", "body", "view"}
        tl, plan = self.state["tl"], self.state["plan"]
        W, H = self.project.fmt["width"], self.project.fmt["height"]
        cams = self.state.setdefault("cams", {})

        last = {}
        mask_cost = {"rasters": 0, "seconds": 0.0, "fallbacks": 0}

        def raster(sh, st):
            es, cam = frame_camera(sh, st, self.project, self.library, cams, tl=self.state["tl"], plan=self.state["plan"])
            posed, layers = {}, {}
            svg = compose_svg(es, st, cam, self.project, self.library, None, posed_out=posed, layers_out=layers)
            png = cairosvg.svg2png(bytestring=svg, output_width=216, output_height=384)
            last.update(es=es, cam=cam, posed=posed, state=st, layers=layers)
            return np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.int16)

        def boxes_of(f_):
            return screen_body_boxes(f_["es"], f_["cam"], self.library, W, H, state=f_["state"], project=self.project, posed=f_["posed"])

        def on_target_share(d, target, f1, f0):
            """(0.5.1) share of the changed pixels on the target's own visible figure in either compared state (alpha of the
            figure cut from the composed frames, see coverage.figure_on_target_share). Falls back to the posed-box exclusive
            share only if a figure cannot be rendered."""
            t0_ = time.perf_counter()
            try:
                states, n = figure_states(target, (f1, f0), boxes_of, W, H)
                mask_cost["rasters"] += n
                return figure_on_target_share(d, states), "figure_alpha"
            except Exception as ex:  # noqa: BLE001 - recorded; the fallback is still a geometric check, never a PASS by default
                mask_cost["fallbacks"] += 1
                self.tr.emit(kind="warning", code="COVERAGE_MASK_FALLBACK", message=f"{target}: {ex}")
                return exclusive_on_target_share(d, boxes_of(f1), target, W, H), "posed_box_exclusive"
            finally:
                mask_cost["seconds"] += time.perf_counter() - t0_

        def actor_ratio(sh, st, sh0, st0, target):
            """(0.4.4) actor-level events: pixels changed anywhere in the frame (half resolution) relative to the target's
            on-screen head-box area. Only this event differs between the two renders, so every changed pixel is its effect;
            the head area is the size reference, so a small eye or thumb change of a small figure still counts and a moving
            figure (walk) is not missed by a static crop."""
            k = 0.5
            res = []
            for s_, t_ in ((sh, st), (sh0, st0)):
                es, cam = frame_camera(s_, t_, self.project, self.library, cams, tl=self.state["tl"], plan=self.state["plan"])
                svg = compose_svg(es, t_, cam, self.project, self.library, None)
                png = cairosvg.svg2png(bytestring=svg, output_width=int(W * k), output_height=int(H * k))
                res.append((np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.int16), es, cam))
            box = screen_head_boxes(res[0][1], res[0][2], self.library, W, H).get(target)
            if not box:
                return 0.0
            area = max(1.0, (box[2] - box[0]) * (box[3] - box[1]) * k * k)
            return float(np.sum(np.abs(res[0][0] - res[1][0]) > 12)) / area

        def actor_of(e):
            if e["channel"] == "prop":
                v = str(e.get("value", ""))
                return v.split(":")[1] if v.startswith("hold:") and v.count(":") >= 2 else None
            return e.get("target") if e["channel"] in ACTOR_CHANNELS else None

        shots = {s["shot_id"]: s for s in plan["shots"]}
        tshots = {s["shot_id"]: s for s in tl["shots"]}
        out = {}
        jobs = []
        for e in tl.get("events", []):
            if e["channel"] in VISUAL_CHANNELS and e.get("index") is not None:
                jobs.append((e["shot_id"], e["index"], e))
        for s in plan["shots"]:
            if s.get("line_action"):
                ts = tshots[s["shot_id"]]
                jobs.append((s["shot_id"], -1, {"start_frame": ts["start_frame"], "end_frame": ts["end_frame"], "channel": "pose"}))
        from .coverage import CUT_INDEX_BASE
        tcuts = tl.get("cuts", [])
        for c in tcuts:  # (0.4) cuts: frame with the cut's set-up vs. the shot's own camera
            nxt = [x["start_frame"] for x in tcuts if x["shot_id"] == c["shot_id"] and x["start_frame"] > c["start_frame"]]
            end = min(nxt + [tshots[c["shot_id"]]["end_frame"]])
            jobs.append((c["shot_id"], CUT_INDEX_BASE + c["index"], {"start_frame": c["start_frame"], "end_frame": end, "channel": "cut",
                                                                     "value": c["camera"]}))
        qcache = self.cache / "qa" / "visibility"
        qstat = {"hits": 0, "misses": 0, "corrupt": 0}
        import cairosvg as _cs
        from importlib import metadata as _md

        def svg_sha(sh_, st_):
            es, cam = frame_camera(sh_, st_, self.project, self.library, cams, tl=self.state["tl"], plan=self.state["plan"])
            return sha_bytes(compose_svg(es, st_, cam, self.project, self.library, None))
        for sid, idx, e in jobs:
            sh = shots[sid]
            a, b = e["start_frame"], max(e["start_frame"] + 1, e["end_frame"])
            frames = sorted({a, (a + b - 1) // 2, max(a, b - 2)})
            best = {"visible": False, "changed_ratio": 0.0, "frame": None}
            samples = []
            for f in frames:
                st = frame_state(tl, plan, f)
                if st.get("black"):
                    continue
                if idx >= CUT_INDEX_BASE:
                    tl0 = dict(tl, cuts=[x for x in tcuts if not (x["shot_id"] == sid and x["index"] == idx - CUT_INDEX_BASE)])
                    sh0 = sh
                elif idx >= 0:
                    tl0 = dict(tl, events=[x for x in tl["events"] if not (x["shot_id"] == sid and x.get("index") == idx)])
                    sh0 = sh
                else:  # line-level pose: counterfactual = speaker in the rest pose
                    tl0 = tl
                    sh0 = dict(sh, actors=[dict(x, pose="neutral") if x["instance_id"] == sh["speaker"] else x for x in sh["actors"]])
                st0 = frame_state(tl0, plan, f) if idx >= 0 else frame_state(tl, dict(plan, shots=[sh0 if s_["shot_id"] == sid else s_ for s_ in plan["shots"]]), f)
                samples.append((f, st, sh0, st0))
            # (0.8) QA cache: the result is a pure function of the SVGs it rasterises (actual + counterfactual per sample frame),
            # the method version, thresholds and renderer; composing is cheap, rasterising is the cost
            qkey = sha_json({"v": VISIBILITY_VERSION, "thr": [threshold, actor_threshold, ON_TARGET_MIN], "cairosvg": _md.version("cairosvg"),
                             "channel": e["channel"], "target": actor_of(e) if 0 <= idx < CUT_INDEX_BASE else None,
                             "samples": [[f, svg_sha(sh, st), svg_sha(sh0, st0)] for f, st, sh0, st0 in samples]})
            qf = qcache / qkey[:2] / f"{qkey}.json"
            if qf.is_file():
                try:
                    cached = json.loads(qf.read_text())
                    if cached.get("key") != qkey:
                        raise ValueError("key mismatch")
                    out[(sid, idx)] = cached["result"]
                    qstat["hits"] += 1
                    continue
                except (ValueError, KeyError, OSError) as ex:
                    qstat["corrupt"] += 1
                    self.tr.emit(kind="warning", code="QA_CACHE_CORRUPT", message=f"{qf.name}: {ex}; recomputed")
            qstat["misses"] += 1
            for f, st, sh0, st0 in samples:
                img1 = raster(sh, st)
                f1 = dict(last)
                d = np.abs(img1 - raster(sh0, st0))
                f0 = dict(last)
                ratio = float(np.mean(d > 12))
                tgt = actor_of(e) if 0 <= idx < CUT_INDEX_BASE else None
                if ratio > best["changed_ratio"]:
                    best = {**best, "visible": best["visible"] or ratio > threshold, "changed_ratio": round(ratio, 5), "frame": f}
                    if tgt and e["channel"] != "prop":
                        sh_, method = on_target_share(d, tgt, f1, f0)
                        best["on_target_method"] = method
                        if sh_ is not None:
                            best["on_target_share"] = round(sh_, 3)
                            best["on_target"] = sh_ >= ON_TARGET_MIN
                        else:
                            # missing geometry / no assignable change → never invent a correct_target PASS
                            best["on_target"] = False
                            best["on_target_share"] = None
                if tgt and not best["visible"]:
                    hr = actor_ratio(sh, st, sh0, st0, tgt)
                    if hr >= best.get("actor_changed_ratio", 0.0):
                        best["actor_changed_ratio"] = round(hr, 5)
                        if hr > actor_threshold:
                            best["visible"] = True
                            best["frame"] = f
            best["channel"] = e["channel"]
            best["value"] = e.get("value")
            out[(sid, idx)] = best
            qf.parent.mkdir(parents=True, exist_ok=True)
            tmp = qf.with_suffix(f".tmp{os.getpid()}")
            tmp.write_text(json.dumps({"key": qkey, "result": best}))
            tmp.replace(qf)  # atomic: a reader never sees a half-written entry
        self.tr.emit(kind="metric", code="QA_VISIBILITY_CACHE", **qstat)
        self.state["qa_visibility_cache"] = qstat
        self.tr.emit(kind="metric", code="COVERAGE_FIGURE_MASKS", rasters=mask_cost["rasters"],
                     seconds=round(mask_cost["seconds"], 3), fallbacks=mask_cost["fallbacks"])
        self.state["coverage_mask_cost"] = {**mask_cost, "seconds": round(mask_cost["seconds"], 3)}
        out.update(self._event_audibility())
        return out

    def _event_audibility(self, min_dbfs: float = -40.0, min_snr_db: float = -10.0) -> dict:
        """(0.4) sfx events: the effect's own contribution (library WAV x gain at its start frame, before loudnorm) must reach
        min_dbfs peak and must not be buried under dialogue (RMS ratio vs. the dialogue in the same window >= min_snr_db)."""
        import numpy as np
        tl = self.state["tl"]
        out = {}
        evs = [e for e in tl.get("events", []) if e["channel"] == "sfx" and e.get("index") is not None]
        if not evs:
            return out
        dia = np.zeros(tl["total_samples"], dtype=np.float32)
        for ln in tl["lines"]:
            a, _ = read_mono(Path(self.state["utts"][ln["line_id"]]["wav"]))
            s0 = ln["start_sample"]
            dia[s0:s0 + len(a)] += a[: max(0, len(dia) - s0)]
        for e in evs:
            ent, pth = self.library.resolve(e["value"])
            a, _ = read_mono(pth)
            g = (10 ** (float(ent.get("gain_db", -12.0)) / 20.0)) * float(e.get("intensity", 1.0))
            x = g * a
            s0 = e["start_frame"] * tl["samples_per_frame"]
            d = dia[s0:s0 + len(x)]
            pk = float(np.max(np.abs(x))) if len(x) else 0.0
            peak = 20 * np.log10(max(1e-9, pk))
            act = np.abs(x) >= 0.1 * pk  # the effect's active part (ignores its silent tail)
            act = act[: len(d)]
            # masking-aware: compare power only in the frequency bands the effect occupies (its spectrum vs. the dialogue's)
            if act.any():
                idx = np.nonzero(act)[0]
                xs, ds = x[idx[0]: idx[-1] + 1], d[idx[0]: idx[-1] + 1]
                X, D = np.abs(np.fft.rfft(xs)) ** 2, np.abs(np.fft.rfft(ds, n=len(xs))) ** 2
                band = X >= 0.01 * X.max()
                px, pd = float(X[band].sum()), float(D[band].sum())
            else:
                px = pd = 0.0
            snr = 99.0 if pd < 1e-12 else 10 * np.log10(max(1e-12, px) / pd)
            ok = peak >= min_dbfs and snr >= min_snr_db
            out[(e["shot_id"], e["index"])] = {"visible": bool(ok), "check": "audibility", "peak_dbfs": round(peak, 1),
                                               "snr_vs_dialogue_db": round(snr, 1), "changed_ratio": None, "frame": e["start_frame"],
                                               "channel": "sfx", "value": e["value"]}
        return out

    def _caption_choice(self, cap_state: dict, sh: dict) -> dict:
        """(0.3) caption box + backing plate, decided once per caption chunk on the chunk's first frame (so storyboard,
        preview and full render agree). Candidates come from the project (safe_area.caption_boxes); default = caption_box."""
        memo = self.state.setdefault("caption_choice", {})
        ck = f"{sh['shot_id']}:{cap_state['start_frame']}"
        if ck in memo:
            return memo[ck]
        safe = self.safe()
        caps = self.project.data["captions"]
        place = caps.get("placement") or {}
        plate = {"mode": "auto", "threshold": 0.16, "color": "#000000", "opacity": 0.55, "radius": 26, "pad": 18, **(caps.get("plate") or {})}
        cands = [list(b) for b in (place.get("candidates") or safe.get("caption_boxes") or [safe["caption_box"]])]
        W, H = self.project.fmt["width"], self.project.fmt["height"]
        res = {"box": cands[0], "index": 0}
        if place.get("mode", "auto") == "fixed" and plate["mode"] == "never":
            memo[ck] = res
            return res
        tl, plan = self.state["tl"], self.state["plan"]
        st0 = frame_state(tl, plan, cap_state["start_frame"])
        cams = self.state.setdefault("cams", {})
        sh, cam = frame_camera(sh, st0, self.project, self.library, cams, tl=self.state["tl"], plan=self.state["plan"])
        svg0 = compose_svg(sh, st0, cam, self.project, self.library, None)
        heads = list(screen_head_boxes(sh, cam, self.library, W, H).values())
        sc = busyness(svg0, post_ops(cam, W, H), cands if place.get("mode", "auto") != "fixed" else cands[:1], W, H, heads,
                      ink_light=caps.get("ink", "light") == "light")
        idx = 0
        margin = float(place.get("prefer_margin", 0.12))
        for i, s in enumerate(sc[1:], 1):
            if s["score"] < sc[idx]["score"] - margin:
                idx = i
        res = {"box": sc[idx]["box"], "index": idx, "scores": sc}
        chosen = sc[idx]
        if plate["mode"] == "always" or (plate["mode"] == "auto" and (chosen["busy"] > plate["threshold"] or chosen["lum"] > 0.6)):
            res["plate"] = plate
            res["plate_reason"] = "always" if plate["mode"] == "always" else f"busy {chosen['busy']} lum {chosen['lum']}"
        memo[ck] = res
        return res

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
            sh0 = plan["shots"][st["shot_index"]]
            sh, cam = frame_camera(sh0, st, self.project, self.library, cams, tl=self.state["tl"], plan=self.state["plan"])
            posed, placed = {}, {}
            svg = compose_svg(sh, st, cam, self.project, self.library, used, posed_out=posed, props_out=placed)
            post = post_ops(cam, self.project.fmt["width"], self.project.fmt["height"])
            heads = screen_head_boxes(sh, cam, self.library, self.project.fmt["width"], self.project.fmt["height"])
            choice = self._caption_choice(st["caption"], sh0) if st["caption"] else None
            cap = layout_caption(st["caption"], caps, choice["box"], self.scale) if st["caption"] else None
            if cap and choice.get("plate"):
                pl = choice["plate"]
                pad = float(pl.get("pad", 18))
                cap["plate"] = {**{k: pl[k] for k in ("color", "opacity", "radius") if k in pl},
                                "box": [round((cap["bbox"][0] - pad) * self.scale, 1), round((cap["bbox"][1] - pad) * self.scale, 1),
                                        round((cap["bbox"][2] + pad) * self.scale, 1), round((cap["bbox"][3] + pad) * self.scale, 1)]}
            key = sha_json({"svg": sha_bytes(svg), "cap": cap and {k: cap[k] for k in ("ops", "font", "stroke", "stroke_fill", "plate") if k in cap},
                            "post": post, "w": self.W, "h": self.H, "r": rid})
            png = _frame_png(fcache, key)
            png.parent.mkdir(parents=True, exist_ok=True)
            jobs[f] = (str(png), svg, cap, self.W, self.H, post)
            # (0.7) production landmarks from the pose matrices of this compose (no second compose): world px, plus their
            # projection through the frame's camera (tilt, warp) in output px
            from .compose import actor_landmarks, planted_foot, to_screen
            DW, DH = self.project.fmt["width"], self.project.fmt["height"]
            landmarks, planted, shapes = {}, {}, {}
            for iid, info in posed.items():
                for name, v in actor_landmarks(info).items():
                    landmarks[f"{iid}:{name}"] = v
                pf = planted_foot(info)
                if pf:
                    planted[iid] = pf
                for hid, shape in ((info.get("res") or {}).get("hand_shapes") or {}).items():
                    shapes[f"{iid}:{hid}"] = shape
            for pid, rec in placed.items():
                landmarks[f"prop:{pid}"] = rec["grip_world"]
                if rec.get("seat_world"):
                    landmarks[f"prop:{pid}:seat"] = rec["seat_world"]
            scr = lambda x, y: [round(v * self.scale, 2) for v in to_screen(cam, DW, DH, x, y)]
            landmarks_screen = {k: scr(v[0], v[1]) for k, v in landmarks.items()}
            props_meta = {pid: {**rec, "box_screen": [round(min(a, b), 1) for a, b in zip(
                scr(rec["box_world"][0], rec["box_world"][1]), scr(rec["box_world"][2], rec["box_world"][3]))] +
                [round(max(a, b), 1) for a, b in zip(scr(rec["box_world"][0], rec["box_world"][1]), scr(rec["box_world"][2], rec["box_world"][3]))]}
                for pid, rec in placed.items()}
            # prop placements + hand boxes for staging crop notes
            hands_xy = {}
            from .compose import anchor_world as _aw
            for iid, info in posed.items():
                for name in (info.get("res") or {}).get("hands") or {}:
                    aw = _aw(info, name)
                    if aw is not None:
                        pad = 40.0 * float(info["A"][0])
                        sx0, sy0 = aw[0] * cam["zoom"] + cam["tx"], aw[1] * cam["zoom"] + cam["ty"]
                        hands_xy[f"{iid}:{name}"] = [sx0 - pad, sy0 - pad, sx0 + pad, sy0 + pad]
            # Part variants actually swapped this frame (bend/foreshorten / pose parts) — E-6 evidence.
            part_variants = {}
            joint_angles = {}
            for iid, info in posed.items():
                swapped = ((info.get("res") or {}).get("swapped") or {})
                if swapped:
                    part_variants[iid] = dict(swapped)
                for jn, ch in (((info.get("res") or {}).get("joint_angles")) or {}).items():
                    joint_angles[f"{iid}:{jn}"] = ch
            # caption_bbox: design-space (geometric_checks vs heads). caption_bbox_screen: output px
            # for delivery overlays (E-6/E-7 handoff — never omit when a caption was laid out).
            cap_bbox = cap["bbox"] if cap else None
            cap_bbox_screen = [round(v * self.scale, 1) for v in cap_bbox] if cap_bbox else None
            meta[f] = {"shot_id": sh["shot_id"], "caption_bbox": cap_bbox, "caption_bbox_screen": cap_bbox_screen,
                       "heads": heads, "camera": cam,
                       "bodies": screen_body_boxes(sh, cam, self.library, self.project.fmt["width"], self.project.fmt["height"],
                                                   state=st, project=self.project, posed=posed),
                       "hands": hands_xy, "landmarks": landmarks, "landmarks_screen": landmarks_screen,
                       "props": {pid: m_["box_screen"] for pid, m_ in props_meta.items()}, "prop_states": props_meta,
                       "hand_shapes": shapes, "part_variants": part_variants, "joint_angles": joint_angles,
                       **({"planted": planted} if planted else {}),
                       "frame_w": self.W, "frame_h": self.H,
                       "design_w": int(self.project.fmt["width"]), "design_h": int(self.project.fmt["height"]),
                       "focus_ids": [sh["focus"]], "state": {k: st[k] for k in ("actors",)},
                       "caption": st["caption"] and " ".join(st["caption"]["words"]),
                       "cut_index": st.get("cut")}
            if choice:
                meta[f]["caption_box"] = choice["box"]
                meta[f]["caption_choice"] = {k: choice[k] for k in ("index", "scores", "plate_reason") if k in choice}
        return jobs, meta

    def s_storyboard(self):
        tl = self.state["tl"]
        mids = [(s["start_frame"] + s["end_frame"] - 1) // 2 for s in tl["shots"]]
        with self.tr.step("storyboard", "render_mid_frames", render_frames, params={"frames": mids}) as r:
            if self.splitscreen:
                from .splitscreen.pipeline import render_feature_frames
                jobs, meta = render_feature_frames(self, mids)
                n = 0
            else:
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
            forced = s["shot_id"] in self.force_shots or "render" in self.force_stages
            with self.tr.step("render", s["shot_id"], render_frames, params={"frames": [fr[0], fr[-1]], "width": self.W, "forced": forced}) as r:
                if self.splitscreen:
                    from .splitscreen.pipeline import render_feature_frames
                    jobs, meta = render_feature_frames(self, fr)
                    n = len(fr)
                    r["reason"], r["status"] = "ok", "ok"
                    r["result"] = {"frames": len(fr), "unique_images": len(fr), "rendered": n, "reused": 0, "splitscreen": True}
                    all_jobs.update(jobs)
                    all_meta.update(meta)
                    continue
                jobs, meta = self._jobs(fr)
                uniq = {j[0]: j for j in jobs.values()}
                before = {p: sha_file(Path(p)) for p in uniq if forced and Path(p).is_file()}
                diverged = []
                n = render_frames(list(uniq.values()), force=forced, diverged=diverged)
                if forced:
                    same = len(before) - len(diverged)  # (0.8) a differing re-render never overwrites the cached reference
                    r["reason"], r["status"] = "forced", "ok"
                    r["result"] = {"frames": len(fr), "unique_images": len(uniq), "rendered": n, "reused": 0,
                                   "identical_to_cached": same, "previously_cached": len(before), "camera": self.state["cams"].get(s["shot_id"])}
                    if diverged:
                        r["result"]["diverged"] = [d["diverged"] for d in diverged][:20]
                        r["warnings"] = [f"forced re-render differs from cache for {len(diverged)} image(s) (non-deterministic renderer?); "
                                         "the cached reference is kept, the new bytes are under cache/frames_diverged/"]
                else:
                    r["reason"] = "cache_hit" if n == 0 else "cache_miss"
                    r["status"] = "cached" if n == 0 else "ok"
                    r["result"] = {"frames": len(fr), "unique_images": len(uniq), "rendered": n, "reused": len(uniq) - n,
                                   "camera": self.state["cams"].get(s["shot_id"])}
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
        save_json(lst, {"frames": [str(p.relative_to(self.cache)) for p in frames], "width": self.W, "height": self.H,
                        "animation_fps": tl.get("fps"), "delivery_fps": self.project.fmt.get("delivery_fps"),
                        "cache_root": "project_cache"})
        self.state["frames"] = frames
        self.state["frame_meta"] = all_meta
        # Persist frame geometry for animqa / transferred packages (deterministic reconstruct if missing later)
        meta_out = {str(f): {k: v for k, v in m.items() if k != "state"} for f, m in all_meta.items()}
        save_json(self.out("review/frame_meta.json"), {"schema_version": "1.1", "width": self.W, "height": self.H,
                                                       "coordinates": FRAME_META_COORDS,
                                                       "animation_fps": tl.get("fps"),
                                                       "delivery_fps": self.project.fmt.get("delivery_fps"),
                                                       "frames": meta_out})

    def s_mix(self):
        if self.splitscreen:
            from .splitscreen.pipeline import mix_feature
            with self.tr.step("mix", "source_edit_stereo", mix_feature) as r:
                meas = mix_feature(self)
                r["outputs"] = [self.state["mix"]]
                r["result"] = meas
            return
        tl, fm, ld = self.state["tl"], self.project.fmt, self.project.data["loudness"]
        sfx = [(e["value"], e["start_frame"], self.library.get(e["value"])["sha256"], float(e.get("intensity", 1.0)))
               for e in tl.get("events", []) if e["channel"] == "sfx"]
        inputs = {"timeline": tl["timeline_sha256"], "wavs": [u["wav_sha256"] for u in self.state["utts"].values()], "loud": ld,
                  **({"sfx": sfx} if sfx else {})}
        key = sha_json(inputs)
        out = self.out("audio/mix.wav")
        cached = self.cache / "mix" / f"{key}.wav"
        with self.tr.step("mix", "dialogue_mix_loudnorm", loudnorm, inputs={"key": key}, params=ld) as r:
            if cached.is_file() and "mix" not in self.force_stages:
                shutil.copyfile(cached, out)
                r["reason"], r["status"] = "cache_hit", "cached"
            else:
                bus = np.zeros(tl["total_samples"], dtype=np.float32)
                for ln in tl["lines"]:
                    a, sr = read_mono(Path(self.state["utts"][ln["line_id"]]["wav"]))
                    s = ln["start_sample"]
                    bus[s:s + len(a)] += a[: max(0, len(bus) - s)]
                fxbus = np.zeros_like(bus)
                for aid, f0, _h, k in sfx:  # (0.4) sfx bus, placed on the event's start frame
                    e, pth = self.library.resolve(aid)
                    a, sr = read_mono(pth)
                    if sr != fm["sample_rate"]:
                        raise StoryPipeError("BAD_SFX", f"{aid}: sample rate {sr} != {fm['sample_rate']}", stage="mix")
                    g = (10 ** (float(e.get("gain_db", -12.0)) / 20.0)) * k
                    s0 = f0 * tl["samples_per_frame"]
                    n = max(0, min(len(a), len(fxbus) - s0))
                    fxbus[s0:s0 + n] += g * a[:n]
                if sfx:
                    bus = bus + fxbus
                    self.state["sfx_bus"] = fxbus
                dry = self.out("audio/dialogue_dry.wav")
                write_pcm16(dry, bus, fm["sample_rate"])
                tmp = self.out("audio/mix_norm.wav")
                st = loudnorm(dry, tmp, ld["target_lufs"], ld["true_peak_db"], ld["lra"], fm["sample_rate"], fm["audio_channels"])
                a, sr = read_mono(tmp)
                a = np.pad(a, (0, max(0, tl["total_samples"] - len(a))))[: tl["total_samples"]]
                write_pcm16(out, a, sr, channels=fm["audio_channels"])
                tmp.unlink()
                cached.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(out, cached)
                r["reason"] = "forced" if "mix" in self.force_stages else "cache_miss"
            meas = measure_loudness(out)
            r["outputs"] = [out]
            r["result"] = meas
            if meas["integrated_lufs"] is not None and abs(meas["integrated_lufs"] - ld["target_lufs"]) > 1.0:
                r["warnings"] = [f"integrated loudness {meas['integrated_lufs']} LUFS off target"]
        self.state["mix"] = out
        self.state["loudness"] = meas

    def deliverable(self, ext):
        slug = self.project.data.get("deliverable_label", "preview_candidate")
        lang = "" if self.lang == self.base_lang else f"_{self.lang}"
        return self.out(f"deliver/{self.ep_id}{lang}_{slug}{'_540' if self.preview else ''}.{ext}")

    def s_encode(self):
        frames = self.state["frames"]
        key = sha_json({"frames": [p.name for p in frames], "audio": sha_file(self.state["mix"]), "enc": self.project.data["encode"],
                        "fmt": self.project.fmt, "w": self.W, "encoder": "image2-0.8"})
        out = self.deliverable("mp4")
        cached = self.cache / "encode" / f"{key}.mp4"
        with self.tr.step("encode", "h264_aac_faststart", encode, inputs={"key": key}, params=self.project.data["encode"]) as r:
            if cached.is_file() and "encode" not in self.force_stages:
                shutil.copyfile(cached, out)
                r["reason"], r["status"] = "cache_hit", "cached"
            else:
                info = encode(frames, self.state["mix"], out, self.project, self.W, self.H)
                cached.parent.mkdir(parents=True, exist_ok=True)
                part = cached.with_suffix(f".part{os.getpid()}")
                shutil.copyfile(out, part)
                part.replace(cached)  # atomic: a parallel produce never reads a half-copied MP4
                r["reason"] = "forced" if "encode" in self.force_stages else "cache_miss"
                r["result"] = {"command": " ".join(info["command"][:6]) + " ...", "frames_in": info["frames_in"]}
            r["outputs"] = [out]
        self.state["mp4"] = out
        phone = (self.project.data.get("encode") or {}).get("phone")
        if phone:
            from .splitscreen.deliver import encode_phone
            pout = self.deliverable("mp4").with_name(self.deliverable("mp4").stem + "_phone.mp4")
            with self.tr.step("encode", "phone_h264_faststart", encode_phone, params=phone) as r:
                info = encode_phone(out, pout, self.project)
                r["outputs"] = [pout]
                r["result"] = {k: info[k] for k in ("crf", "faststart", "bytes")}
            self.state["phone_mp4"] = pout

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
            checks = geometric_checks(tl, plan, meta, self.safe(), self.project.data["director"]["cameras"],
                                      frame_w=self.W, frame_h=self.H)
            r["result"] = {c["id"]: c["status"] for c in checks}
            r["warnings"] = [f"{c['id']}: {c['status']}" for c in checks if c["status"] != "pass"]
        with self.tr.step("review", "construction_hand_prop", "storypipe.construction") as r:
            from .construction import evaluate_held_event, validate_construction
            c_items = []
            for sh in plan.get("shots", []):
                for act in sh.get("actors", []):
                    rig = self.library.rig(act["rig"])
                    c_items.append({"shot_id": sh["shot_id"], "actor": act["instance_id"], "rig": act["rig"],
                                    **validate_construction(rig)})
                for p in sh.get("props", []):
                    hb = p.get("held_by") or {}
                    if not hb:
                        continue
                    holder = next((a for a in sh["actors"] if a["instance_id"] == hb.get("actor")), None)
                    if not holder:
                        continue
                    prop_ent = self.library.get(p["asset_id"])
                    c_items.append({"shot_id": sh["shot_id"], "prop": p.get("prop_id") or p["requested"],
                                    "anchor": hb.get("anchor"),
                                    **evaluate_held_event(self.library.rig(holder["rig"]), prop_ent,
                                                          anchor=hb.get("anchor") or "right_hand")})
            save_json(self.out("review/construction.json"), {"schema_version": "1.0", "items": c_items})
            r["result"] = {"items": len(c_items),
                           "statuses": {s: sum(1 for i in c_items if i.get("status") == s)
                                        for s in ("pass", "fail", "not_evaluated")}}
            r["outputs"] = [self.out("review/construction.json")]
            if self.skipped_checks:
                r["warnings"] = [f"skipped:{s['stage']}:{s['reason']}" for s in self.skipped_checks]
        with self.tr.step("review", "action_coverage_visible", "counterfactual render per event (with vs without)") as r:
            from .coverage import apply_visibility, planned_coverage
            ac = self.state.get("action_coverage") or planned_coverage(self.state["episode"], plan)
            if self.review_profile == "draft":  # (0.8) draft: no counterfactual renders; every visibility stage not_evaluated
                vis = {}
                r["reason"] = "not_evaluated"
                self.skipped_checks.append({"stage": "review", "reason": "draft_profile", "skipped": ["visibility_counterfactual"]})
            else:
                vis = self._event_visibility()
            ac = apply_visibility(ac, vis, self.state["episode"].get("visual_review"))
            ac["event_visibility"] = [{"shot_id": k[0], "index": k[1], **v} for k, v in sorted(vis.items())]
            ac["on_target_check"] = {"method": "figure_alpha", **(self.state.get("coverage_mask_cost") or {})}
            p_ = self.out("review/action_coverage.json")
            save_json(p_, ac)
            r["outputs"] = [p_]
            r["result"] = {"counts": ac["counts"], "status": ac["status"], "events_checked": len(vis),
                           "events_not_visible": sum(not v["visible"] for v in vis.values())}
            r["warnings"] = ac["blocking"]
            self.state["action_coverage"] = ac
        draft = self.review_profile == "draft"
        checks.append({"id": "action_coverage", "status": "not_evaluated" if draft else ac["status"], "blocking": ac["blocking"][:20],
                       "counts": ac["counts"], "uncovered_direction_blocks": [u["block"] for u in ac["uncovered_direction_text"]],
                       **({"reason": "draft profile: visibility not checked"} if draft else {})})
        checks.append({"id": "events_have_visible_effect", "status": "not_evaluated" if draft else ("pass" if all(v["visible"] for v in vis.values()) else "fail"),
                       "not_visible": [f"{k[0]}#{k[1]}" for k, v in vis.items() if not v["visible"]][:20], "checked": len(vis)})
        if draft:
            checks.append({"id": "review_profile", "status": "not_evaluated", "profile": "draft",
                           "note": "draft run: slow QA skipped, never a final candidate; produce again without --draft"})
        wmodel = self.project.data["tools"].get("whisper_model", "small")
        lang = self.state["episode"].get("language") or "en"
        speech_skipped = any("speech_model" in (s.get("skipped") or []) for s in self.skipped_checks) or self.review_profile == "draft"
        with self.tr.step("review", "transcript_whisper", transcribe, params={"model": wmodel, "prompt": None, "language": lang, "decoding": dict(WHISPER_DECODING), "cpu_threads": WHISPER_THREADS, "compute_type": WHISPER_COMPUTE_TYPE,
                          "mode": "not_evaluated (model-free seed)" if speech_skipped else "per-line windows of the final mix (primary) + whole mix (info)"}) as r:
            if speech_skipped:
                # Model-free render regression: do not load Whisper; mark speech checks explicitly.
                tc = {"status": "not_evaluated", "wer": None, "heard": None, "diffs": [],
                      "reason": "speech_check_skipped_draft_profile" if self.review_profile == "draft" else "speech_check_skipped_model_free_seed",
                      "note": "Whisper not run (draft profile)" if self.review_profile == "draft" else "Whisper not run; parent voice/align artifacts were seeded"}
                r["reason"] = "not_evaluated"
                r["status"] = "cached"
                r["result"] = {"status": "not_evaluated", "wer": None, "reason": tc["reason"]}
                self.skipped_checks.append({"stage": "review", "reason": "draft_profile" if self.review_profile == "draft" else "model_free_seed",
                                            "skipped": ["whisper_transcript", "speech_model"]})
            else:
                import tempfile
                words = transcribe(self.state["mix"], wmodel, prompt=None, language=lang)
                heard_whole = " ".join(w["word"] for w in words)
                script = " ".join(l["text"] for l in tl["lines"])
                mixa, msr = read_mono(self.state["mix"])
                pad = int(0.15 * msr)
                parts = []
                with tempfile.TemporaryDirectory() as td:
                    for ln in tl["lines"]:
                        seg = mixa[max(0, ln["start_sample"] - pad): ln["end_sample"] + pad]
                        wp = Path(td) / f"{ln['line_id']}.wav"
                        write_pcm16(wp, seg, msr)
                        parts.append(" ".join(w["word"] for w in transcribe(wp, wmodel, prompt=None, language=lang)))
                heard = " ".join(parts)
                tc = transcript_check(script, heard)
                tc["heard"] = heard
                tc["heard_per_line"] = {ln["line_id"]: p_ for ln, p_ in zip(tl["lines"], parts)}
                whole = transcript_check(script, heard_whole)
                tc["whole_mix"] = {"heard": heard_whole, "wer": whole["wer"], "status": whole["status"],
                                   "note": "single long-form pass; Whisper can stop early on long non-English audio, so it is informational"}
                r["result"] = {"wer": tc["wer"], "status": tc["status"], "whole_mix_wer": whole["wer"]}
                if tc["status"] != "pass":
                    r["warnings"] = [f"transcript WER {tc['wer']}: {tc['diffs'][:6]}"]
        for c in checks:
            self.tr.qa(c["id"], c["status"], how="automated geometric")
        if speech_skipped:
            self.tr.qa("transcript_matches_script", "not_evaluated", how="skipped (model-free seed; Whisper not run)")
        else:
            self.tr.qa("transcript_matches_script", tc["status"], wer=tc["wer"], how="faster-whisper on final mix")
        checklist = [{"id": c["id"], "status": c["status"], "how": "automated"} for c in checks]
        checklist.append({"id": "transcript_matches_script", "status": tc["status"],
                          "how": "not_evaluated (model-free seed)" if speech_skipped else "automated (faster-whisper on final mix)"})
        checklist += [{"id": i, "status": "needs_visual_review", "how": "inspect frames/contact sheet"} for i in
                      self.project.data.get("review_checklist", [])]
        timings = [{"shot_id": s["shot_id"], "line_id": s["line_id"], "start_frame": s["start_frame"], "end_frame": s["end_frame"],
                    "start_s": round(s["start_frame"] / tl["fps"], 3), "end_s": round(s["end_frame"] / tl["fps"], 3)} for s in tl["shots"]]
        rev = {"schema_version": "1.0", "run": str(self.run_dir), "episode_id": self.ep_id, "language": self.lang, "status_label": "preview_candidate_unapproved",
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
            self.tr.asset_use(aid, e)
        utts = {k: u for k, u in self.state["utts"].items() if not str(k).startswith("block:")}
        cost = {"amount": round(sum(float((u.get("cost") or {}).get("amount") or 0) for u in utts.values()), 6), "currency": "USD",
                "items": len(utts), "basis": "sum of per-line provider costs (local providers: 0)"}
        man = {"schema_version": "1.1", "created_utc": utc_now(), "episode_id": self.ep_id, "run": self.run_dir.name,
               "run_id": self.run_id, "production_id": self.production_id, "language": self.lang, "base_language": self.base_lang,
               "lineage": self.lineage, "fingerprint": self.fp,
               "characters": self.state.get("characters", {}),
               "voice_registry": {r_: {"voice_id": v["voice_id"], "version": v["version"], "provider": v["provider"],
                                       "provider_voice": v.get("provider_voice"), "language": v["language"], "approval": v["approval"]["status"],
                                       "sha256": sha_json(v)} for r_, v in self.state.get("voices", {}).items()},
               "cost": cost, "environment": "environment.json",
               "label": "PREVIEW / CANDIDATE - draft art, candidate voices, not approved for publishing",
               "engine": eng, "command": self.argv, "inputs": self.input_hashes,
               "episode_file": file_record(self.ep_path, self.project.root),
               "plan_sha256": self.state["plan"]["plan_sha256"], "timeline_sha256": self.state["tl"]["timeline_sha256"],
               "coverage": self.state["plan"]["coverage"], "assets_used": assets,
               "voices": [{k: u.get(k) for k in ("line_id", "role", "voice_id", "voice_version", "provider", "voice", "lang", "speed", "model",
                                                 "model_version", "package", "license", "approval", "cache_key", "wav_sha256", "cost")}
                          for u in utts.values()],
               **({"source_media": {"id": self.state["source_entry"]["id"], "sha256": self.state["source_entry"]["sha256"],
                                    "probe": self.state["source_entry"].get("probe")}} if self.splitscreen and self.state.get("source_entry") else {}),
               "aligner": load_json(self.run_dir / "alignment.json")["aligner"], "renderer": renderer_identity(self.project),
               "loudness": self.state["loudness"], "verify": {k: self.state["verify"][k] for k in ("status", "checks", "duration_s")},
               "outputs": [file_record(p, self.project.root) for p in (self.state["mp4"], self.state["srt"], self.state["thumb"],
                           self.state["storyboard"], Path(self.state["review"]["contact_sheet"]), self.run_dir / "timeline.json",
                           self.run_dir / "plan.json")],
               "publishing": "not published; no paid APIs used" if self.local_only else "not published"}
        with self.tr.step("provenance", "manifest", "storypipe.produce.provenance") as r:
            from .redact import redact
            p = self.out("provenance.json")
            save_json(p, redact(man))
            r["outputs"] = [p]
        return man

    # ---------------------------------------------------------------- driver
    def snapshot_inputs(self) -> dict:
        """Copy every structured input into <run>/inputs/files/<project-relative path> (replay/rerender read from here)."""
        root = self.run_dir / "inputs" / "files"
        files = {}

        def put(src: Path, rel: str):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            files[rel] = {"sha256": sha_file(dst), "bytes": dst.stat().st_size}

        put(self.project.file(PROJECT_FILE), PROJECT_FILE)
        if "series_preset" in self.project.data:
            from .presets import resolved_record
            save_json(self.run_dir / "inputs" / "resolved_preset.json", resolved_record(self.project.data))
        snapf = self.project.snapshot / "files" if self.project.snapshot else None
        if snapf and self.ep_path.is_relative_to(snapf):
            ep_rel = str(self.ep_path.relative_to(snapf))
        elif self.ep_path.is_relative_to(self.project.root):
            ep_rel = str(self.ep_path.relative_to(self.project.root))
        else:
            ep_rel = f"_external/{self.ep_path.name}"
        put(self.ep_path, ep_rel)
        lib_rel = self.project.data["paths"]["library"]
        put(self.library.manifest_path, f"{lib_rel}/manifest.json")
        if self.library.index_path.is_file():
            put(self.library.index_path, f"{lib_rel}/library_index.json")
        if self.project.data["paths"].get("substitutions"):
            put(self.project.file(self.project.data["paths"]["substitutions"]), self.project.data["paths"]["substitutions"])
        reg_rel = self.project.data["paths"].get("registry", "registry")
        for f in registry_files(self.project):
            put(f, f"{reg_rel}/{f.parent.name}/{f.name}")
        dec = self.decisions_path()
        if dec.is_file():
            put(dec, str(dec.relative_to(self.project.root)))
        doc = {"schema_version": "1.0", "kind": "storypipe.run_inputs", "episode": ep_rel, "language": self.lang,
               "fingerprint": self.fp, "input_hashes": self.input_hashes, "files": files,
               "note": "Media (SVG assets, model weights) are referenced by hash via the library index / environment, not copied."}
        save_json(self.run_dir / "inputs" / "inputs.json", doc)
        return doc

    def decisions_path(self) -> Path:
        return self.project.opt_path("decisions", "decisions") / f"{self.production_id}.jsonl"

    def ingest_decisions(self):
        p = self.decisions_path()
        if not p.is_file():
            return 0
        import json as _j
        n = 0
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                a = _j.loads(line)
                self.tr.emit(kind="agent_annotation", source="agent", annotation=a, note="agent-supplied (not engine-observed)")
                n += 1
        return n

    def _hydrate_voices_contract(self, short_voices: dict) -> tuple[dict, dict]:
        """Expand shortened utterances.json voice refs into full registry records for provenance.

        utterances.json stores ``{role: {voice_id, version}}``; ``s_provenance`` needs provider /
        language / approval. Fail closed when a voice_id cannot be loaded from the registry.
        """
        voices, chars = {}, {}
        ep = self.state.get("episode") or {}
        for role, meta in (short_voices or {}).items():
            if isinstance(meta, dict) and meta.get("provider") and isinstance(meta.get("approval"), dict):
                voices[role] = meta
                continue
            vid = meta.get("voice_id") if isinstance(meta, dict) else meta
            if not vid:
                raise StoryPipeError("SEED_VOICE_INCOMPLETE", f"role {role}: utterances voices entry missing voice_id",
                                     stage="voice")
            try:
                voices[role] = self.registry.voice(vid)
            except StoryPipeError as e:
                raise StoryPipeError("SEED_VOICE_MISSING", f"role {role}: cannot resolve voice_id {vid} from registry ({e.message})",
                                     stage="voice") from e
            if isinstance(meta, dict) and meta.get("version") is not None and voices[role].get("version") != meta["version"]:
                self.tr.emit(kind="warning", code="SEED_VOICE_VERSION_DRIFT",
                             message=f"role {role}: registry version {voices[role].get('version')} != seeded {meta['version']}")
            if ep:
                rv = resolve_role_voice(ep, role, self.registry)
                if rv.get("character"):
                    ch = self.registry.character(rv["character"]["id"])
                    chars[role] = {"character_id": ch["character_id"], "version": ch["version"],
                                   "approval": ch["approval"]["status"], "rig": ch["rig"], "species": ch["species"],
                                   "sha256": sha_json(ch)}
        return voices, chars

    def _hydrate_stage(self, stage: str) -> bool:
        """Seed voice/align/compile artifacts from a parent run (model-free render regression).

        Copies saved WAVs + utterances / alignment / timeline into the new run and state so ML
        voice/align are not required. Returns True when hydration succeeded and the stage can be skipped.
        Voice WAV paths must exist and match ``wav_sha256`` when recorded (fail closed).
        """
        parent = self.seed_parent
        if parent is None or not parent.is_dir():
            return False
        mapping = {
            "voice": ("utterances.json", "utts", "voice"),
            "align": ("alignment.json", "aligns", None),
            "compile": ("timeline.json", "tl", None),
        }
        if stage not in mapping:
            return False
        fname, state_key, voice_dir = mapping[stage]
        src = parent / fname
        if not src.is_file():
            self.tr.emit(kind="warning", code="SEED_MISSING", message=f"cannot seed {stage}: {src} missing")
            return False
        with self.tr.span(stage, kind="stage"):
            with self.tr.step(stage, f"seed_from_parent_{fname}", "storypipe.produce._hydrate_stage") as r:
                data = load_json(src)
                dst = self.out(fname)
                save_json(dst, data)
                if stage == "voice":
                    utts = data.get("utterances") or {}
                    for lid, u in utts.items():
                        wp = Path(u.get("wav") or "")
                        if not wp.is_file():
                            cand = parent / "voice" / (wp.name if wp.name else f"{lid}.wav")
                            if cand.is_file():
                                wp = cand
                            else:
                                # also try any wav under parent/voice matching line id prefix
                                alt = parent / "voice"
                                hits = sorted(alt.glob(f"{lid}*.wav")) if alt.is_dir() else []
                                wp = hits[0] if hits else wp
                        if not wp.is_file():
                            raise StoryPipeError("SEED_WAV_MISSING",
                                                 f"cannot seed voice: WAV for {lid} missing (looked at {u.get('wav')})",
                                                 stage="voice", details=[{"line_id": lid}])
                        got = sha_file(wp)
                        expect = u.get("wav_sha256")
                        if expect and got != expect:
                            raise StoryPipeError("SEED_WAV_HASH_MISMATCH",
                                                 f"WAV hash mismatch for {lid}: file {got[:12]}… != recorded {expect[:12]}…",
                                                 stage="voice", details=[{"line_id": lid, "path": str(wp)}])
                        dest = self.out(f"voice/{wp.name}")
                        if not dest.is_file():
                            shutil.copyfile(wp, dest)
                        # re-hash after copy (fail closed if copy truncated)
                        if sha_file(dest) != got:
                            raise StoryPipeError("SEED_WAV_HASH_MISMATCH",
                                                 f"copied WAV hash mismatch for {lid}", stage="voice")
                        utts[lid] = {**u, "wav": str(dest), "wav_sha256": got}
                    voices, chars = self._hydrate_voices_contract(data.get("voices") or {})
                    # rewrite utterances voices as short refs (stable on-disk contract) but keep full in state
                    short = {role: {"voice_id": v["voice_id"], "version": v["version"]} for role, v in voices.items()}
                    save_json(dst, {**data, "voices": short or data.get("voices") or {}, "utterances": utts})
                    self.state["utts"] = utts
                    self.state["voices"] = voices
                    self.state["characters"] = chars
                elif stage == "align":
                    self.state["aligns"] = data.get("lines") or data
                elif stage == "compile":
                    self.state["tl"] = data
                r["reason"] = "seeded_from_parent"
                r["status"] = "cached"
                r["result"] = {"parent": str(parent), "file": fname}
                r["outputs"] = [dst]
                self.skipped_checks.append({"stage": stage, "reason": "seeded_from_parent", "skipped": ["speech_model"]})
                self.tr.emit(kind="stage_seeded", stage=stage, parent=str(parent), note="model-free path; speech/review ML checks skipped")
        return True

    def run(self, until: str | None = None) -> dict:
        from . import envinfo
        from .runs import finalize_run
        eng = engine_identity()
        t0 = time.perf_counter()
        self.tr.activate()
        stages = STAGES[: STAGES.index(until) + 1] if until else STAGES
        status, err, done = "ok", None, []
        try:
            self.tr.emit(kind="run_start", command=self.argv, engine_full=eng, episode=str(self.ep_path), run_dir=str(self.run_dir),
                         local_only=self.local_only, allow_remote=self.allow_remote, preview=self.preview, inputs=self.input_hashes,
                         language=self.lang, base_language=self.base_lang, fingerprint=self.fp, lineage=self.lineage,
                         force_shots=sorted(self.force_shots), force_stages=sorted(self.force_stages),
                         seed_parent=str(self.seed_parent) if self.seed_parent else None,
                         skip_stages=sorted(self.skip_stages),
                         mode=self.mode, mode_source=self.mode_info["source"],
                         cache=str(self.cache), stages=stages, cwd=os.getcwd())
            with self.tr.span("setup", kind="stage"):
                env = envinfo.collect(self.project)
                from .redact import redact
                env = redact(env)
                save_json(self.run_dir / "environment.json", env)
                self.tr.emit(kind="environment", engine=eng, code_integrity=env["code_integrity"], python=env["python"],
                             dependencies_sha256=env["dependencies_sha256"], tools=env["tools"],
                             project_git={k: env["project"].get(k) for k in ("commit", "dirty", "diff_sha256")})
                ci = env["code_integrity"]
                if ci.get("modified") or ci.get("missing") or eng.get("git_dirty"):
                    self.tr.emit(kind="warning", code="ENGINE_CODE_MODIFIED", message=f"engine code differs from its release: {ci}")
                if env["project"].get("dirty"):
                    self.tr.emit(kind="warning", code="PROJECT_DIRTY",
                                 message=f"series project has uncommitted changes ({len(env['project']['changed_files'])} files)")
                inp = self.snapshot_inputs()
                self.tr.emit(kind="inputs_snapshot", files=len(inp["files"]), path="inputs/inputs.json")
                self.ingest_decisions()
            self._code0 = env["code_integrity"].get("tree_sha256")
            for s in stages:
                if s in self.skip_stages and self._hydrate_stage(s):
                    done.append(s)
                    continue
                with self.tr.span(s, kind="stage"):
                    getattr(self, f"s_{s}")()
                done.append(s)
            if len(done) == len(STAGES):
                for name, fn in getattr(self, "extra_stages", []):
                    with self.tr.span(name, kind="stage"):
                        fn(self)
                    done.append(name)
        except StoryPipeError as e:
            status, err = "failed", e.as_dict()
        except Exception as e:  # recorded, then reported as internal error
            import traceback as _tb
            status, err = "failed", {"code": "INTERNAL", "message": f"{type(e).__name__}: {e}", "traceback": _tb.format_exc(limit=10)}
        try:
            end_ci = envinfo.code_integrity().get("tree_sha256")
            if getattr(self, "_code0", None) and end_ci != self._code0:
                self.tr.emit(kind="warning", code="ENGINE_CODE_CHANGED_DURING_RUN", message="installed engine code changed while the run executed")
        except Exception:  # noqa: BLE001
            pass
        cost = {"amount": round(sum(float((u.get("cost") or {}).get("amount") or 0) for u in self.state.get("utts", {}).values()), 6),
                "currency": "USD"}
        self.tr.emit(kind="run_end", status=status, error=err, completed_stages=done, failed_stage=None if status == "ok" else
                     (err or {}).get("stage") or (stages[len(done)] if len(done) < len(stages) else None),
                     usage={**_usage(), "wall_s": round(time.perf_counter() - t0, 3)}, cost=cost)
        self.tr.deactivate()
        log = self.run_dir / "production_log.md"
        log.write_text(render_markdown(self.tr.events), encoding="utf-8")
        fin = finalize_run(self.run_dir, self.project)
        res = {"status": status, "run": str(self.run_dir), "run_id": self.run_id, "production_id": self.production_id,
               "mode": self.mode, "mode_source": self.mode_info["source"],
               "language": self.lang, "trace": str(self.tr.path), "production_log": str(log), "production_report": fin["report"],
               "bundle": fin["bundle"], "run_manifest": fin["manifest"], "until": until or "provenance", "error": err,
               "lineage": self.lineage}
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
