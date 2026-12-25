"""Production orchestrator delegating stage bodies to focused stage modules."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from ..buildinfo import engine_identity
from ..errors import StoryPipeError
from ..library import Library
from ..project import Project
from ..registry import Registry
from ..trace import Tracer, _usage, render_markdown
from ..util import load_json, save_json
from . import hydrate as _hydrate
from . import qa as _qa
from . import stages_prep as _prep
from . import stages_deliver as _deliver
from . import stages_render as _render
from . import stages_review as _review

STAGES = ["validate", "plan", "voice", "align", "compile", "storyboard", "render", "mix", "encode", "verify", "deliver",
          "review", "provenance"]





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
        from ..localize import base_language
        self.base_lang = base_language(ep_raw)
        self.lang = lang or self.base_lang
        self.fp, self.input_hashes = _hydrate.run_fingerprint(self.project, self.ep_path, self.library, self.lang)
        self.production_id = _hydrate.production_id(self.project, self.ep_id, self.lang, preview)
        self.run_id = _hydrate.new_run_id()
        self.run_dir = self.project.path("runs") / self.ep_id / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=False)  # immutable runs: never reuse a directory
        self.tr = Tracer(self.run_dir / "trace.jsonl", run_id=self.run_id, root=self.project.root, production_id=self.production_id)
        from ..redact import redact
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
        from ..modes import resolve_mode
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


    def s_validate(self):
        return _prep.s_validate(self)

    def s_plan(self):
        return _prep.s_plan(self)

    def s_voice(self):
        return _prep.s_voice(self)

    def s_align(self):
        return _prep.s_align(self)

    def s_compile(self):
        return _prep.s_compile(self)

    def _event_visibility(self, threshold: float = 0.004, actor_threshold: float = 0.005) -> dict:
        return _qa.measure_event_visibility(self, threshold=threshold, actor_threshold=actor_threshold)

    def _event_audibility(self, min_dbfs: float = -40.0, min_snr_db: float = -10.0) -> dict:
        return _qa.measure_event_audibility(self, min_dbfs=min_dbfs, min_snr_db=min_snr_db)

    def _caption_choice(self, cap_state: dict, sh: dict) -> dict:
        return _qa.choose_caption_box(self, cap_state, sh)

    def _jobs(self, frames: list[int]):
        return _render.build_jobs(self, frames)

    def s_storyboard(self):
        return _render.s_storyboard(self)

    def s_render(self):
        return _render.s_render(self)

    def s_mix(self):
        return _deliver.s_mix(self)

    def deliverable(self, ext):
        slug = self.project.data.get("deliverable_label", "preview_candidate")
        lang = "" if self.lang == self.base_lang else f"_{self.lang}"
        return self.out(f"deliver/{self.ep_id}{lang}_{slug}{'_540' if self.preview else ''}.{ext}")

    def s_encode(self):
        return _deliver.s_encode(self)

    def s_verify(self):
        return _deliver.s_verify(self)

    def s_deliver(self):
        return _deliver.s_deliver(self)

    def s_review(self):
        return _review.s_review(self)

    def s_provenance(self):
        return _review.s_provenance(self)

    def snapshot_inputs(self) -> dict:
        return _hydrate.snapshot_inputs(self)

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
        return _hydrate.hydrate_voices_contract(self, short_voices)

    def _hydrate_stage(self, stage: str) -> bool:
        return _hydrate.hydrate_stage(self, stage)

    def run(self, until: str | None = None) -> dict:
        from .. import envinfo
        from ..runs import finalize_run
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
                from ..redact import redact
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
