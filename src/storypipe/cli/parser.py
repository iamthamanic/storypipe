"""CLI argparse parser construction, clip-bridge dispatch, and main entrypoint."""
from __future__ import annotations

from .common import emit

import argparse
import json
import sys

from .. import __version__
from ..errors import StoryPipeError
from .handlers_core import (
    cmd_animqa, cmd_assets, cmd_compare_video, cmd_contract,
    cmd_doctor, cmd_import, cmd_log, cmd_modes, cmd_preflight,
    cmd_review, cmd_stage, cmd_validate, cmd_version,
)
from .handlers_runs import cmd_compare, cmd_diagnose, cmd_inspect, cmd_replay, cmd_rerender, cmd_trace
from .handlers_registry import cmd_character, cmd_hand_gates, cmd_procedural_hand, cmd_registry, cmd_voice

def build_parser():
    ap = argparse.ArgumentParser(prog="storypipe", description="Deterministic 2D episode production engine (data-driven).")
    ap.add_argument("--version", action="version", version=f"storypipe {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable JSON envelope on stdout")
    common.add_argument("--project", default=".", help="series project root (contains storypipe.project.json)")
    nested = argparse.ArgumentParser(add_help=False)
    nested.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    nested.add_argument("--project", default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", parents=[common], help="engine version + git commit").set_defaults(fn=cmd_version)
    sub.add_parser("doctor", parents=[common], help="check toolchain and project").set_defaults(fn=cmd_doctor)
    a = sub.add_parser("assets", parents=[common], help="asset library operations")
    asub = a.add_subparsers(dest="assets_cmd", required=True)
    asub.add_parser("index", parents=[nested])
    s = asub.add_parser("search", parents=[nested])
    for x in (s,):
        x.add_argument("query", nargs="*")
        x.add_argument("--kind"); x.add_argument("--rig"); x.add_argument("--angle"); x.add_argument("--status")
        x.add_argument("--limit", type=int, default=50)
    s = asub.add_parser("show", parents=[nested]); s.add_argument("asset_id")
    s = asub.add_parser("preview", parents=[nested]); s.add_argument("asset_id"); s.add_argument("--out"); s.add_argument("--width", type=int)
    s = asub.add_parser("contact-sheet", parents=[nested]); s.add_argument("query", nargs="*"); s.add_argument("--ids", nargs="*")
    s.add_argument("--kind"); s.add_argument("--rig"); s.add_argument("--angle"); s.add_argument("--limit", type=int, default=48)
    s.add_argument("--out"); s.add_argument("--title")
    asub.add_parser("validate", parents=[nested])
    s = asub.add_parser("stage", parents=[nested]); s.add_argument("svg"); s.add_argument("--kind", required=True)
    s.add_argument("--target", required=True, help="library-relative destination path"); s.add_argument("--entry", help="JSON manifest patch {at:[...], value:{...}}")
    s = asub.add_parser("import", parents=[nested]); s.add_argument("staged")
    s = asub.add_parser("manifest-patch", parents=[nested], help="(0.3) data-only rig patch: skeleton / poses / body_box")
    s.add_argument("--at", required=True, help="dotted path, e.g. rigs.<rig>.poses"); s.add_argument("--value"); s.add_argument("--value-file")
    s.add_argument("--note")
    a.set_defaults(fn=cmd_assets)
    for name, until, hlp in (("validate", "validate", "validate episode + library"), ("plan", "plan", "director plan + coverage"),
                             ("align", "align", "word timing + mouth cues"),
                             ("compile", "compile", "compile timeline"), ("preview", "storyboard", "storyboard preview (mid frame per shot)"),
                             ("render", "verify", "render + mix + encode + verify (no review)"), ("produce", None, "full production")):
        s = sub.add_parser(name, parents=[common], help=hlp)
        s.add_argument("episode")
        s.add_argument("--local-only", action="store_true", default=True, help="block remote/paid providers (default and enforced)")
        s.add_argument("--preview", action="store_true", help="half-resolution render")
        s.add_argument("--draft", action="store_true", help="(0.8) draft review profile: skip the visibility counterfactual and Whisper (not_evaluated, never final)")
        s.add_argument("--lang", help="produce this language from the plan's localization layer (default: base language)")
        s.add_argument("--allow-remote", action="store_true", help="explicitly allow remote/paid providers (also needs project voice_policy.allow_remote)")
        s.add_argument("--mode", choices=["cartoon", "splitscreen"], help="override production mode (cartoon | splitscreen)")
        s.set_defaults(fn=cmd_validate if name == "validate" else cmd_stage(until))
    c = sub.add_parser("modes", parents=[common], help="list available production modes (cartoon | splitscreen)")
    c.set_defaults(fn=cmd_modes)
    sub.add_parser(
        "clip",
        help="podcast/video clip pipeline (delegates to podclip; run 'storypipe clip --status' to check)",
    )
    c = sub.add_parser("contract", parents=[common], help="production data contract: schemas, capabilities, validation")
    csub = c.add_subparsers(dest="contract_cmd", required=True)
    x = csub.add_parser("schema", parents=[nested]); x.add_argument("name", nargs="?")
    csub.add_parser("capabilities", parents=[nested])
    x = csub.add_parser("validate", parents=[nested]); x.add_argument("plan")
    c.set_defaults(fn=cmd_contract)
    x = sub.add_parser("import", parents=[common], help="convert an older/authoring format into an episode_plan v3 (or rig2 → native library)")
    x.add_argument("source")
    x.add_argument("--format", required=True, choices=["episode-v2", "katulu-authoring-v1", "katulu-rig2-library"])
    x.add_argument("--episode", help="episode.json (v2) holding dialogue, for katulu-authoring-v1")
    x.add_argument("--rig-id", help="native rig id for katulu-rig2-library (default katulu_rig2)")
    x.add_argument("--out", "-o", required=True, help="episode plan path, or library/ directory for katulu-rig2-library")
    x.set_defaults(fn=cmd_import)
    x = sub.add_parser("preflight", parents=[common], help="per-asset readiness: approved|present|compatible|missing")
    x.add_argument("plan"); x.add_argument("--out"); x.add_argument("--lang"); x.add_argument("--allow-remote", action="store_true")
    x.add_argument("--mode", choices=["cartoon", "splitscreen"], help="override production mode (cartoon | splitscreen)")
    x.set_defaults(fn=cmd_preflight)
    for nm, fn, hlp in (("inspect", cmd_inspect, "summary of a run (ids, lineage, stages, versions, outputs)"),
                        ("diagnose", cmd_diagnose, "rule-based diagnosis of a (failed) run")):
        s = sub.add_parser(nm, parents=[common], help=hlp); s.add_argument("run"); s.set_defaults(fn=fn)
    s = sub.add_parser("compare", parents=[common], help="diff two runs (versions, voices, assets, timing, frames, outputs)")
    s.add_argument("run_a"); s.add_argument("run_b"); s.set_defaults(fn=cmd_compare)
    s = sub.add_parser("compare-video", parents=[common], help="(0.9) side-by-side video of two runs or a run and a reference file")
    s.add_argument("a"); s.add_argument("b"); s.add_argument("--out", required=True); s.set_defaults(fn=cmd_compare_video)
    s = sub.add_parser("replay", parents=[common], help="re-execute a run from its input snapshot with a cold cache and verify output hashes")
    s.add_argument("run"); s.add_argument("--keep-cache", action="store_true"); s.set_defaults(fn=cmd_replay)
    s = sub.add_parser("rerender", parents=[common], help="new run (lineage) re-rendering selected shots/stages; everything else from cache")
    s.add_argument("run"); s.add_argument("--shot", action="append"); s.add_argument("--stage", action="append", choices=["voice", "align", "render", "mix", "encode"])
    s.add_argument("--current-inputs", action="store_true", help="use current project files instead of the parent's input snapshot")
    s.set_defaults(fn=cmd_rerender)
    t = sub.add_parser("trace", parents=[common], help="agent annotations (recorded as agent-supplied)")
    tsub = t.add_subparsers(dest="trace_cmd", required=True)
    x = tsub.add_parser("annotate", parents=[nested]); g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--run"); g.add_argument("--plan"); x.add_argument("--lang"); x.add_argument("--preview", action="store_true")
    x.add_argument("--kind", default="note", choices=["decision", "note", "change", "review", "issue"]); x.add_argument("--message", "-m", required=True)
    x.add_argument("--actor", default="agent"); x.add_argument("--rationale"); x.add_argument("--data", help="JSON")
    t.set_defaults(fn=cmd_trace)
    g = sub.add_parser("registry", parents=[common], help="registry maintenance")
    gsub = g.add_subparsers(dest="registry_cmd", required=True)
    x = gsub.add_parser("migrate-voices", parents=[nested]); x.add_argument("--map", action="append", help="ROLE=voice_id")
    g.set_defaults(fn=cmd_registry)
    v = sub.add_parser("voice", parents=[common], help="voice registry: list|show|audition|register|approve")
    vsub = v.add_subparsers(dest="voice_cmd", required=True)
    vsub.add_parser("list", parents=[nested])
    x = vsub.add_parser("show", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--lang")
    x = vsub.add_parser("register", parents=[nested]); x.add_argument("--file"); x.add_argument("--id"); x.add_argument("--name")
    x.add_argument("--provider"); x.add_argument("--provider-voice"); x.add_argument("--language"); x.add_argument("--accent")
    x.add_argument("--description"); x.add_argument("--speed", type=float, default=1.0); x.add_argument("--performance-speed", help="JSON map")
    x.add_argument("--performances", nargs="*"); x.add_argument("--license"); x.add_argument("--sample-text", action="append", help="lang=text")
    x.add_argument("--provider-config", help="JSON (e.g. import takes)"); x.add_argument("--allow-remote", action="store_true")
    x = vsub.add_parser("audition", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--text", action="append"); x.add_argument("--lang")
    x.add_argument("--no-transcribe", action="store_true"); x.add_argument("--allow-remote", action="store_true")
    x = vsub.add_parser("approve", parents=[nested]); x.add_argument("voice_id"); x.add_argument("--by", required=True); x.add_argument("--note")
    x = vsub.add_parser("synth", parents=[nested], help="production stages up to voice for an episode (0.1 'storypipe voice <episode>')")
    x.add_argument("episode"); x.add_argument("--lang"); x.add_argument("--preview", action="store_true"); x.add_argument("--allow-remote", action="store_true")
    v.set_defaults(fn=cmd_voice)
    ch = sub.add_parser("character", parents=[common], help="character registry + onboarding")
    chs = ch.add_subparsers(dest="character_cmd", required=True)
    x = chs.add_parser("search", parents=[nested]); x.add_argument("query", nargs="*")
    for nm in ("gaps", "workorder"):
        x = chs.add_parser(nm, parents=[nested]); x.add_argument("character_id"); x.add_argument("--rig", help="for an unregistered rig")
    x = chs.add_parser("define", parents=[nested]); x.add_argument("character_id"); x.add_argument("--name"); x.add_argument("--description")
    x.add_argument("--rig"); x.add_argument("--species"); x.add_argument("--voice", action="append", help="lang=voice_id")
    x.add_argument("--views", nargs="*"); x.add_argument("--expressions", nargs="*"); x.add_argument("--poses", nargs="*"); x.add_argument("--costumes", nargs="*")
    x.add_argument("--notes"); x.add_argument("--allow-voice-change", action="store_true"); x.add_argument("--reason")
    x = chs.add_parser("samples", parents=[nested]); x.add_argument("character_id"); x.add_argument("--allow-remote", action="store_true")
    for nm in ("check", "show"):
        x = chs.add_parser(nm, parents=[nested]); x.add_argument("character_id")
    x = chs.add_parser("register", parents=[nested]); x.add_argument("character_id"); x.add_argument("--approve", action="store_true")
    x.add_argument("--by"); x.add_argument("--note")
    chs.add_parser("list", parents=[nested])
    ch.set_defaults(fn=cmd_character)
    # Review command with subcommands: show (default), export, serve
    r = sub.add_parser("review", parents=[common], help="review packet, HTML export, or local review server")
    rsub = r.add_subparsers(dest="review_cmd")
    # Default: show review.json (original behavior)
    x = rsub.add_parser("show", parents=[nested], help="show review.json (default if no subcommand)")
    x.add_argument("run")
    # Export: single-file HTML
    x = rsub.add_parser("export", parents=[nested], help="export single-file HTML for review")
    x.add_argument("run")
    x.add_argument("--out", "-o", help="output HTML path (default: <run>/review_ui.html)")
    # Serve: local HTTP server
    x = rsub.add_parser("serve", parents=[nested], help="start local review server with live edit sync")
    x.add_argument("run")
    x.add_argument("--port", type=int, default=8787, help="server port (default 8787)")
    x.add_argument("--no-browser", action="store_true", help="do not open browser automatically")
    r.set_defaults(fn=cmd_review)
    s = sub.add_parser("animqa", parents=[common], help="(0.5.1/0.7) animation quality diagnostics (JSON+MD; never artistic approval)")
    s.add_argument("run"); s.add_argument("--out", help="output directory (default: runs/<episode>/annotations/<run_id>/animqa)")
    s.add_argument("--landmarks", help="optional landmarks JSON {frame:{name:[x,y]}}")
    s.add_argument("--contacts", help="optional contact phases JSON")
    s.add_argument("--compare", help="second run for regression comparison")
    s.add_argument("--contact-sheet", action="store_true", help="also write a keyframe contact sheet when PNGs exist")
    s.add_argument("--shot", help="(0.7) select one shot")
    s.add_argument("--frames", help="(0.7) select a frame range a:b (inclusive)")
    s.add_argument("--event", help="(0.7) select an event window <shot>#<index>")
    s.add_argument("--onion-before", type=int, default=1); s.add_argument("--onion-after", type=int, default=1)
    s.add_argument("--limit", type=int, default=24, help="max onion / off-peg images")
    s.add_argument("--flip", action="store_true", help="(0.7) ordered PNG sequence + looping GIF per set-up")
    s.add_argument("--register", help="(0.7) off-peg: register frames on this landmark (e.g. h:hip)")
    s.add_argument("--register2", help="second landmark (adds rotation + scale to the registration)")
    s.add_argument("--sbs", help="(0.7) second run: side-by-side sheets aligned on word anchors")
    s.set_defaults(fn=cmd_animqa)
    s = sub.add_parser("log", parents=[common], help="execution log of a run"); s.add_argument("run")
    s.add_argument("--steps", action="store_true", help="include every step event"); s.add_argument("--stage")
    s.add_argument("--all", action="store_true", help="all invocations in the trace, not just the last")
    s.add_argument("--write-md", action="store_true", help="regenerate production_log.md")
    s.set_defaults(fn=cmd_log)
    # Gated PoC — not on produce path; requires --experimental
    s = sub.add_parser(
        "procedural-hand",
        parents=[common],
        help="(experimental PoC) procedural grasp+motion SVG evidence; OFF produce path",
    )
    s.add_argument("--experimental", action="store_true",
                   help="required gate; without it the command fails closed")
    s.add_argument("--out", help="evidence directory (default: ~/storypipe-private/evidence-procedural-hand)")
    s.add_argument("--frames", type=int, default=48)
    s.add_argument("--fps", type=int, default=24)
    s.add_argument("--side", choices=["right", "left"], default="right")
    s.add_argument("--no-mp4", action="store_true")
    s.set_defaults(fn=cmd_procedural_hand)
    # PH-G00…G07 fail-closed acceptance (issue #4); does not merge/release.
    s = sub.add_parser(
        "hand-gates",
        parents=[common],
        help="(hand integration) fail-closed G00–G07 gate checker; READY only with full evidence",
    )
    s.add_argument("--gate", choices=list("g00 g01 g02 g03 g04 g05 g06 g07".split()),
                   help="run a single gate (writes .qa/evidence/hand-integration/<gate>/result.json)")
    s.add_argument("--mode", choices=["ready", "production", "matrix"], default="ready",
                   help="aggregate mode (default: ready = READY_FOR_REVIEW technical gates)")
    s.add_argument("--allow-dirty", action="store_true", help="permit dirty tree (dev only)")
    s.add_argument("--private", action="store_true", help="write single-gate result under private evidence")
    s.add_argument("--out", help="write aggregate JSON to this path")
    s.set_defaults(fn=cmd_hand_gates)
    return ap


VOICE_SUBCOMMANDS = {"list", "show", "register", "audition", "approve", "synth", "-h", "--help"}
CLIP_STATUS_TOKENS = {"--status", "status"}


def _handle_clip(rest: list[str]) -> int:
    from ..clip_bridge import find_podclip, run_podclip
    want_json = "--json" in rest
    if rest and set(rest).issubset(CLIP_STATUS_TOKENS | {"--json"}) and (set(rest) & CLIP_STATUS_TOKENS):
        info = find_podclip()
        ns = argparse.Namespace(cmd="clip", json=want_json)
        def _human(p):
            b = p["bridge"]
            if b["available"]:
                ver = f" {b['version']}" if b["version"] else ""
                return f"podclip available ({b['mode']}{ver}): {b['location']}"
            return f"podclip unavailable — {b['install_hint']}"
        return emit(ns, {"status": "ok", "bridge": info}, _human)
    try:
        return run_podclip(rest)
    except StoryPipeError as e:
        if want_json:
            print(json.dumps({"ok": False, "command": "clip", "engine_version": __version__,
                              "status": "failed", "error": e.as_dict()}, indent=2, default=str))
        else:
            print(f"error [{e.code}]: {e.message}", file=sys.stderr)
            if e.details:
                print(json.dumps(e.details, indent=2, default=str)[:4000], file=sys.stderr)
        return 1


REVIEW_SUBCOMMANDS = {"show", "export", "serve", "-h", "--help"}


def main(argv=None):
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "clip":
        return _handle_clip(argv[1:])
    if len(argv) >= 2 and argv[0] == "voice" and argv[1] not in VOICE_SUBCOMMANDS and not argv[1].startswith("-"):
        argv.insert(1, "synth")  # 0.1 compatibility: 'storypipe voice <episode>'
    # Backwards compatibility: 'storypipe review <run>' -> 'storypipe review show <run>'
    if len(argv) >= 2 and argv[0] == "review" and argv[1] not in REVIEW_SUBCOMMANDS and not argv[1].startswith("-"):
        argv.insert(1, "show")
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except StoryPipeError as e:
        payload = {"status": "failed", "error": e.as_dict()}
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "command": args.cmd, "engine_version": __version__, **payload}, indent=2, default=str))
        else:
            print(f"error [{e.code}]: {e.message}", file=sys.stderr)
            if e.details:
                print(json.dumps(e.details, indent=2, default=str)[:4000], file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
