"""The StoryPipe production data contract: shipped JSON Schemas + machine-readable capabilities."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from . import __version__
from .errors import StoryPipeError

SCHEMAS = {
    "episode_plan": ("episode_plan.v3.schema.json", "3.5", "the one production input (authored episode/director plan + localization layer)"),
    "project": ("project.v1.schema.json", "1.0", "series project config storypipe.project.json"),
    "voices": ("voices.v1.schema.json", "1.0", "LEGACY 0.1 speaker voice profiles; migrate with 'storypipe registry migrate-voices'"),
    "voice": ("voice.v1.schema.json", "1.0", "voice registry entry (registry/voices/<id>.json)"),
    "character": ("character.v1.schema.json", "1.0", "character registry entry (registry/characters/<id>.json)"),
    "substitutions": ("substitutions.v1.schema.json", "1.0", "explicit coverage substitutions"),
    "library_manifest": ("library_manifest.v1.schema.json", "1.0", "asset library manifest"),
}
EVENT_CHANNELS = {
    "expression": "swap eye/brow overlay of target actor (value = expression id available for rig+view)",
    "effect": "screen-space effect asset shown in the window (value = effect id)",
    "camera_zoom": "multiply shot camera zoom about screen centre (value 0.5-3.0), step easing",
    "pose": "body pose from the rig's pose specs (0.3: joint deltas on skeleton rigs; tweened); missing -> explicit substitution",
    "body": "(3.2) procedural body motion of target actor (value = lean_in|lean_back|recoil|shake|tremble|bounce|jump|nod|head_tilt|laugh|puff_up|slump; optional intensity)",
    "hand": "(3.2) hand shape override 'left|right|both:<shape>' from the rig's hand glyphs",
    "cut_to_black": "black frames from the anchor (last shot: ends picture)",
    "prop": "(3.3) prop interaction, target = block prop id: hold:<actor>:<anchor> | release | throw[:dx,dy] | drop | place:<x>,<y> | hide | show; transitions start from the prop's real position",
    "look": "(3.3) gaze of target actor: <actor id> | camera | left | right | up | down | away (pupils move; path-only eye art shifts with the face)",
    "clip": "(3.3) interaction clip of target actor from the rig's 'clips' (pose key sequence, optional loop), e.g. scroll_phone",
    "sfx": "(3.3) sound effect from the library (sfx/<id>, PCM WAV) mixed on the sfx bus at the anchor; intensity = linear gain factor",
}
COMMANDS = ["version", "doctor", "contract schema|capabilities|validate", "import", "preflight [--lang]",
            "assets index|search|show|preview|contact-sheet|validate|stage|import|manifest-patch",
            "validate", "plan", "align", "compile", "preview", "render", "produce [--lang] [--allow-remote]",
            "inspect <run>", "diagnose <run>", "replay <run>", "compare <runA> <runB>", "rerender <run> --shot X | --stage Y",
            "trace annotate --run|--plan", "registry migrate-voices",
            "voice list|show|register|audition|approve|synth", "character search|gaps|workorder|define|samples|check|register|show|list",
            "review <run>", "animqa <run> [--landmarks] [--contacts] [--compare]", "log <run>"]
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
        "accepted_majors": {"episode_plan": [3], "project": [1], "voices": [1], "substitutions": [1], "library_manifest": [1],
                            "voice": [1], "character": [1]},
        "localization": {"layer": "episode_plan.localizations.<lang> (3.1): per-line text/tts_text/captions/anchor_map; one plan, many languages",
                         "recomputed_per_language": ["voice audio", "word timing", "visemes (rhubarb phonetic for non-English)", "captions", "timeline"],
                         "unmapped_word_anchor": "error", "canon": "project canon.localized.<lang> (warning if absent)"},
        "registries": {"characters": "registry/characters/<id>.json (character.v1), versioned with history/",
                       "voices": "registry/voices/<id>.json (voice.v1), approval explicit, approved voices never swapped automatically"},
        "trace": {"file": "runs/<episode>/<run_id>/trace.jsonl", "ids": ["production_id (stable)", "run_id (unique)", "event_id", "span_id/parent_id", "step_id (stable)"],
                  "sources": ["engine", "agent"], "redaction": "pattern + secret-named env values, at write time",
                  "artifacts": ["production_report.md", "production_log.md", "run_manifest.json", "environment.json", "inputs/", "deliver/*_production_bundle.zip"]},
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
        "prop_interaction": {"start_held": "blocks[].props[].held_by {actor, anchor}", "anchors": "skeleton hand ids (wrist + grip_px) or rig 'anchors' {name: {part, at{angle}}}",
                             "verbs": ["hold", "release", "throw", "drop", "place", "hide", "show"], "tween_frames": "director.prop_tween_frames (default 3)"},
        "hand_over_layer": "(0.5/0.5.1) hand glyph elements with id 'over' are drawn in front of the prop that hand holds; with several held props each hand's over-layer is lifted after that hand's props",
        "limb_foreshortening": "(0.5) pose limbs.<arm>.upper / reach / hand_scale (0.2-2.0): upper-arm / forearm length and hand size for limbs pointing at or away from the camera; blends lerp from 1.0",
        "coverage_stages": "(0.5/0.5.1) stages {executed, visible_change, correct_target, kind_match, components} + human stages; correct_target uses posed body+hand extent; change dominated by another actor fails",
        "prop_hide_hold": "(0.5.1) hide→hold / missing transition origins no longer KeyError; hidden tween origins use layout placement",
        "animqa": "(0.5.1) storypipe animqa <run>: frame inspector, onion plan, motion/contact/staging diagnostics; JSON+MD evidence only (never artistic approval)",
        "construction_rules": "(0.5.1) optional rig construction + hand–prop metadata; absent → not_evaluated; no universal human proportions",
        "face_art_patch": "(0.5) manifest patch may re-point rigs.<rig>.angles.<view>.eyes / mouths (imported art only), e.g. one shared expression library for several rigs",
        "inserts": "(0.4.6) camera mode prop frames the first world prop where it is at the set-up start (held, thrown, placed); prop z foreground draws over the background foreground layer",
        "mouth_sets": "(0.4.5) emotional mouth sets: rig angles.<view>.mouth_sets.<set>.<viseme> + rig mouth_set_for {expression: set}; lip-sync keeps the viseme, the actor's current expression picks the set (fallback: default mouths)",
        "outfits": "(0.4) one base rig per character; clothing = rig 'outfits' (part swaps, added layers, hidden parts) chosen by cast.outfit, actor.outfit or shot.outfits",
        "drawing_changes": "(0.4) pose 'parts' {part: variant} and rig 'cycles' (walk) swap part drawings (rig 'parts')",
        "multi_shot_lines": "(0.4) shot.cuts: further camera set-ups inside one line at measured word anchors (match cuts, inserts, reverse shots)",
        "body_motions": {k: v for k, v in __import__("storypipe.rigmotion", fromlist=["MOTIONS"]).MOTIONS.items()},
        "pose_easing": ["linear", "overshoot"],
        "captions": {"chunk_words": [1, 5], "explicit_word_ranges": True, "emphasis": ["normal", "punch"], "auto_chunker": True},
        "timebase": {"sample_rate": 48000, "animation_fps": 12, "delivery_fps": 24, "frames": "half-open integer ranges"},
        "voice_providers": {"kokoro": "builtin, local, free; languages en-us en-gb es fr hi it ja pt zh (no German)",
                            "import": "builtin, recorded takes",
                            "plugins": "project voice_providers.<name>.adapter='module:Class' or entry point group 'storypipe.voice_providers'; remote/paid need voice_policy.allow_remote + --allow-remote"},
        "preflight_statuses": ["approved", "present", "compatible", "missing", "optional_absent", "blocked"],
        "asset_statuses": ["draft", "candidate", "approved"],
        "determinism": "same plan + project + library + voices + engine version + model hashes -> same frames/audio hashes (content-addressed caches)",
        "not_supported": ["limb poses on rigs without a skeleton (they get whole-body motion only)", "leg joints (sitting/walking use drawing swaps, not leg bones)",
                          "lip-sync for overlapping speakers", "music bus (only sfx)", "multiple lines per shot (use cuts for several set-ups per line)",
                          "camera moves other than eased camera_zoom", "true 3D head turns (gaze = pupils/face shift)"],
        "commands": COMMANDS,
    }
    if project is not None:
        d = project.data["director"]
        caps["project"] = {"name": project.data["name"], "root": str(project.root), "cameras": sorted(d["cameras"]),
                           "transitions": {k: v for k, v in d["transition_effects"].items()},
                           "prop_layouts": sorted(d["prop_layout"]), "registry": project.data["paths"].get("registry", "registry"),
                           "voice_providers": sorted(project.data.get("voice_providers", {}))}
    if library is not None:
        m = library.manifest
        caps["library"] = {"rigs": {r: {"species": v.get("species"), "views": sorted(v["angles"]), "poses": v.get("poses", ["neutral"]),
                                        "costumes": v.get("costumes", ["role_default"]),
                                        "expressions": sorted({e for ang in v["angles"].values() for e in ang.get("eyes", {})})} for r, v in m.get("rigs", {}).items()},
                           "props": sorted(m.get("props", {})), "backgrounds": sorted(m.get("backgrounds", {})), "effects": sorted(m.get("effects", {})),
                           "asset_count": len(library.index)}
    return caps
