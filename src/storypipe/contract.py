"""The StoryPipe production data contract: shipped JSON Schemas + machine-readable capabilities."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from . import __version__
from .errors import StoryPipeError

SCHEMAS = {
    "series_preset": ("series_preset.v1.schema.json", "1.0", "versioned production profiles and module switches"),
    "episode_plan": ("episode_plan.v3.schema.json", "3.9", "the one production input (authored episode/director plan + localization layer)"),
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
    "view": "(3.6) view change of target actor: <view> (head and body) | head:<view> | body:<view>; combinations from rig view_combinations",
    "contact": "(3.7) declared contact phase of target actor: '<anchor>@<target>' (target prop:<id> | bg:<point> | ground | <actor>:<landmark>), tolerance_px, kind; measured per frame by animqa, no solver",
    "hold": "(3.6) exact hold: body | face | camera | all (target actor, or none for camera/all actors) keep their start-frame state for the window",
    "overlay": "(3.9) overlay asset anchored to a target actor landmark (value = overlay id or overlay/<id>); follows the pose",
    "shimmer": "(3.9) light streak masked to the target actor silhouette (value unused or colour)",
    "sequence": "(3.9) start a PNG sequence at the anchor (target = prop id); without this event sequences still start at frame 0",
    "rhythm": "(3.9) repeating peaks at value Hz; couples body motion, optional overlay, and repeated sfx",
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
                      "katulu-authoring-v1": "katulu-scriptwriter director_plan.json (+ its episode.json)",
                      "katulu-rig2-library": "katulu.rig2.rig.v0 (+ part SVGs) → native library/manifest (see docs/RIG2_NATIVE_CONTRACT.md)"},
        "views": ["front", "three_quarter_left", "three_quarter_right", "profile_left", "profile_right", "back",
                  "back_three_quarter_left", "back_three_quarter_right"],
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
        "prop_hide_hold": "(0.5.1) a hidden prop has no on-screen origin: hold makes it appear in the hand (no tween); release/throw/drop/place of a hidden prop fail with PROP_STATE",
        "animation_control": {
            "contract": "(0.6, 3.6) top-level 'animation' (project director.animation = defaults); absent = legacy renders",
            "exposure": "animation.exposure / shots[].exposure {body, face, camera: frames per drawing}; cells restart at every camera set-up; lip-sync stays on ones unless face is set",
            "hold_channel": "channel 'hold' value body|face|camera|all (target actor or none): the group shows its start-frame state for exactly the event window",
            "keys": "clip keys {pose, frames, kind, tween, ease, via, moving_hold}; plan clip events may carry their own keys; clip end rest|hold",
            "key_kinds": __import__("storypipe.rigmotion", fromlist=["KEY_KINDS"]).KEY_KINDS,
            "key_swaps": "blend_half (legacy) | at_key: drawings change on the first frame of a transition",
            "arcs": "key via [dx, dy]: quadratic root path; timing from the key ease (space and time separate)",
            "cut_policy": "continue (legacy, continuity of action) | snap: transitions complete at a cut, camera_zoom ends at a cut unless persist",
            "camera_zoom": "ease_frames + curve (linear|ease_in|ease_out|ease_in_out|overshoot), persist",
            "channel_order": "list (legacy, last listed wins) | start (latest start wins); validate warns about list-order shadowing",
            "views": "actors[].head_view + channel 'view' (<view>|head:<view>|body:<view>); rig view_combinations {body: [heads]} and skeleton.necks {view: [x, y]}; head part transplanted at the neck, no fake 3D turn",
            "rig_joints": "skeleton.joints {name: {part, parent: root|upper|head|<hand>|<joint>, pivot [x,y] | {view: [x,y]}, secondary?}}; pose joints {name: deg | {rot, sx, sy, dx, dy}}; nested parts get relative matrices",
            "secondary": "animation.secondary + joint secondary {driver: torso|head|root_x|root_y, gain, delay, decay, max_deg}: follow-through against the driver's velocity, settles to rest; hands cannot be secondary",
            "head_scale": "pose head_scale [sx, sy] (0.5-1.6): local head squash / stretch about the neck"},
        "hybrid_layers": {
            "raster_assets": "(0.8) prop views / background layers as RGBA PNG or PNG sequences (exposure, loop, frame_grips); library-root bound, hashed, engine-made <image>",
            "render3d": "(0.8) project render3d {command, version, timeout_s}: GLB job/1.0 -> renderer -> output/1.0 validated -> raster layer with projected pivot / grips (render3d.import_layer); fail closed",
            "review_profiles": "(0.8) produce --draft: visibility counterfactual + Whisper not_evaluated; final runs everything",
            "qa_cache": "(0.8) cache/qa/visibility keyed by composed SVG hashes + method/threshold/renderer versions"},
        "contacts_and_grips": {
            "contract": "(0.7, 3.7) prop grips (library props.<id>.views.<view>.grips {name: {at, type, hand_shapes, sides, rot_range, over, class?, diameter_px?}}), hold:<actor>:<anchor>:<grip>, held_by.grip, channel contact",
            "landmarks": "review/frame_meta.json 1.1: world + screen landmarks (hands, anchors, hip, neck, ground, joints, walk feet, prop grips), prop_states, hand_shapes, planted; coordinate spec in 'coordinates'",
            "walk": "rig cycles.walk {part, variants, phase_frames, travel: stepped, stride_px, feet {variant: {foot: [x, y]}}, plant {variant: foot}}: stride-locked steps, planted-foot landmarks",
            "seat_surface": "(0.8.1 / SPX-13) props.<id>.views.<view>.seat_surface {y, x:[lo,hi]}; contact value hip@prop:<id>:seat",
            "qa": "animqa: per-frame grip check (hand shape / side / rotation / lock residual through the hold), contact distance, foot slide, crops, prop over face; missing data -> not_evaluated"},
        "ik_two_bone": "(0.8.1 / SPX-02) skeleton.ik_chains + pose.ik {chain: {target:[x,y], pole, blend, limits}}; analytic 2-bone, residual reported; no general IK",
        "jaw_channel": "(0.8.1 / SPX-07a) joint 'jaw' (parent head) with rot or jaw_deg; drawing swaps via parts / bend tables — no separate face engine",
        "bend_drawings": "(0.8.1 / SPX-17) skeleton.joints.*.drawings or skeleton.bend_drawings select part variants by joint angle",
        "rig2_import": "(0.8.1) storypipe import --format katulu-rig2-library: maps katulu.rig2.rig.v0 into native library + skeleton (see docs/RIG2_NATIVE_CONTRACT.md)",
        "animqa": "(0.5.1) storypipe animqa <run>: frame inspector, onion plan, motion/contact/staging diagnostics; JSON+MD evidence only (never artistic approval)",
        "construction_rules": "(0.5.1) optional rig construction + hand–prop metadata; absent → not_evaluated; no universal human proportions",
        "face_art_patch": "(0.5) manifest patch may re-point rigs.<rig>.angles.<view>.eyes / mouths (imported art only), e.g. one shared expression library for several rigs",
        "inserts": "(0.4.6) camera mode prop frames the first world prop where it is at the set-up start (held, thrown, placed); prop z foreground draws over the background foreground layer",
        "mouth_sets": "(0.4.5) emotional mouth sets: rig angles.<view>.mouth_sets.<set>.<viseme> + rig mouth_set_for {expression: set}; lip-sync keeps the viseme, the actor's current expression picks the set (fallback: default mouths)",
        "outfits": "(0.4) one base rig per character; clothing = rig 'outfits' (part swaps, added layers, hidden parts) chosen by cast.outfit, actor.outfit or shot.outfits",
        "drawing_changes": "(0.4) pose 'parts' {part: variant} and rig 'cycles' (walk) swap part drawings (rig 'parts')",
        "multi_shot_lines": "(0.4) shot.cuts: further camera set-ups inside one line at measured word anchors (match cuts, inserts, reverse shots)",
        "body_motions": {k: v for k, v in __import__("storypipe.rigmotion", fromlist=["MOTIONS"]).MOTIONS.items()},
        "pose_easing": __import__("storypipe.rigmotion", fromlist=["EASINGS"]).EASINGS,
        "captions": {"chunk_words": [1, 5], "explicit_word_ranges": True, "emphasis": ["normal", "punch"], "auto_chunker": True},
        "timebase": {"sample_rate": 48000, "animation_fps": 12, "delivery_fps": 24, "frames": "half-open integer ranges"},
        "voice_providers": {"kokoro": "builtin, local, free; languages en-us en-gb es fr hi it ja pt zh (no German)",
                            "import": "builtin, recorded takes",
                            "plugins": "project voice_providers.<name>.adapter='module:Class' or entry point group 'storypipe.voice_providers'; remote/paid need voice_policy.allow_remote + --allow-remote"},
        "preflight_statuses": ["approved", "present", "compatible", "missing", "optional_absent", "blocked"],
        "asset_statuses": ["draft", "candidate", "approved"],
        "determinism": "same plan + project + library + voices + engine version + model hashes -> same frames/audio hashes (content-addressed caches)",
        "splitscreen": {
            "optional": "(0.9) inactive unless project features.splitscreen / layout.regions or plan source_edit is set",
            "source_media": "library source_media.<id> {path, status}: hashed local picture+sound, fail closed on missing/changed files",
            "source_edit": "plan source_edit {media, blocks[{id, source_in_s, source_out_s, crops?}], crossfade_ms, hold_ms}: original stereo kept, no per-line trim/normalize",
            "layout": "project layout.regions {name: {x,y,w,h,kind: cartoon|source_video}} + seam {y, height, color}",
            "offscreen": "cast.<role>.offscreen: speaker needs no staged actor; on-screen mouths stay closed",
            "captions": "project captions.style=speaker_badge + captions.speakers.<ROLE> {label, color}: pill + badge above the seam",
            "series_data": "characters, colours, block lists and crop positions stay in the series project"},
        "not_supported": ["limb poses on rigs without a skeleton (they get whole-body motion only)",
                          "lip-sync for overlapping speakers", "music bus (only sfx)", "multiple lines per shot (use cuts for several set-ups per line)",
                          "camera moves other than eased camera_zoom", "true 3D head turns (gaze = pupils/face shift; head_view swaps drawings)",
                          "general physics / mesh deformation / OpenToonz production runtime"],
        "commands": COMMANDS,
    }
    if project is not None:
        if "series_preset" in project.data:
            from .presets import summary
            caps["series_preset"] = summary(project.data)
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
