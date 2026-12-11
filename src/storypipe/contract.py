"""The StoryPipe production data contract: shipped JSON Schemas + machine-readable capabilities."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from . import __version__
from .errors import StoryPipeError

SCHEMAS = {
    "episode_plan": ("episode_plan.v3.schema.json", "3.0", "the one production input (authored episode/director plan)"),
    "project": ("project.v1.schema.json", "1.0", "series project config storypipe.project.json"),
    "voices": ("voices.v1.schema.json", "1.0", "speaker voice profiles"),
    "substitutions": ("substitutions.v1.schema.json", "1.0", "explicit coverage substitutions"),
    "library_manifest": ("library_manifest.v1.schema.json", "1.0", "asset library manifest"),
}
EVENT_CHANNELS = {
    "expression": "swap eye/brow overlay of target actor (value = expression id available for rig+view)",
    "effect": "screen-space effect asset shown in the window (value = effect id)",
    "camera_zoom": "multiply shot camera zoom about screen centre (value 0.5-3.0), step easing",
    "pose": "requested body pose; v0.1 rigs support 'neutral' only -> needs an explicit substitution",
    "cut_to_black": "black frames from the anchor (last shot: ends picture)",
}
ANCHOR_EDGES = ["start", "end", "after_pause", "word_start", "word_end"]
STAGES = ["authored plan (episode_plan v3)", "resolved plan (runs/<ep>/<fp>/plan.json)", "compiled timeline (timeline.json)"]


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict:
    if name not in SCHEMAS:
        raise StoryPipeError("UNKNOWN_SCHEMA", f"unknown schema {name}; known: {sorted(SCHEMAS)}")
    return json.loads(resources.files("storypipe").joinpath("schemas", SCHEMAS[name][0]).read_text(encoding="utf-8"))


def schema_path(name: str) -> str:
    return str(resources.files("storypipe").joinpath("schemas", SCHEMAS[name][0]))


def capabilities(project=None, library=None) -> dict:
    caps = {
        "engine": {"name": "storypipe", "version": __version__},
        "contract": {k: {"schema_version": v[1], "file": v[0], "purpose": v[2]} for k, v in SCHEMAS.items()},
        "accepted_majors": {"episode_plan": [3], "project": [1], "voices": [1], "substitutions": [1], "library_manifest": [1]},
        "stages": STAGES,
        "importers": {"episode-v2": "StoryPipe v4 handoff episodes/*.json (schema_version 2.x-draft)",
                      "katulu-authoring-v1": "katulu-scriptwriter director_plan.json (+ its episode.json)"},
        "views": ["front", "three_quarter_left", "three_quarter_right", "profile_left", "profile_right", "back"],
        "visemes": list("XABCDEFGH"), "viseme_source": "Rhubarb Lip Sync (phonetic, dialog-text guided)",
        "word_timing": "faster-whisper word timestamps on each generated line, mapped to script tokens; fail closed on unmeasured words",
        "camera_modes": {"world": "fixed world framing", "head": "frame focus actor's head at preset height",
                         "group": "fit all heads in block", "prop": "insert on first world prop"},
        "event_channels": EVENT_CHANNELS, "anchor_edges": ANCHOR_EDGES,
        "prop_attach": ["speaker", "focus", "<actor id>", "screen"],
        "captions": {"chunk_words": [1, 5], "explicit_word_ranges": True, "emphasis": ["normal", "punch"], "auto_chunker": True},
        "timebase": {"sample_rate": 48000, "animation_fps": 12, "delivery_fps": 24, "frames": "half-open integer ranges"},
        "voice_providers": {"kokoro": "local, free", "import": "recorded takes", "openai": "remote+paid, blocked by --local-only, not implemented"},
        "preflight_statuses": ["approved", "present", "compatible", "missing", "optional_absent"],
        "asset_statuses": ["draft", "candidate", "approved"],
        "determinism": "same plan + project + library + voices + engine version + model hashes -> same frames/audio hashes (content-addressed caches)",
        "not_supported_v0_1": ["pose swaps / limb rigs", "costume overlays", "lip-sync for overlapping speakers", "music/SFX buses",
                               "multiple lines per shot", "eased camera moves"],
        "commands": ["version", "doctor", "contract schema|capabilities|validate", "import", "preflight", "assets index|search|show|preview|contact-sheet|validate|stage|import",
                     "validate", "plan", "voice", "align", "compile", "preview", "render", "produce", "review", "log"],
    }
    if project is not None:
        d = project.data["director"]
        caps["project"] = {"name": project.data["name"], "root": str(project.root), "cameras": sorted(d["cameras"]),
                           "transitions": {k: v for k, v in d["transition_effects"].items()},
                           "prop_layouts": sorted(d["prop_layout"]), "voices_file": project.data["paths"].get("voices")}
    if library is not None:
        m = library.manifest
        caps["library"] = {"rigs": {r: {"species": v.get("species"), "views": sorted(v["angles"]), "poses": v.get("poses", ["neutral"]),
                                        "costumes": v.get("costumes", ["role_default"]),
                                        "expressions": sorted(next(iter(v["angles"].values())).get("eyes", {}))} for r, v in m.get("rigs", {}).items()},
                           "props": sorted(m.get("props", {})), "backgrounds": sorted(m.get("backgrounds", {})), "effects": sorted(m.get("effects", {})),
                           "asset_count": len(library.index)}
    return caps
