import json
from pathlib import Path

import pytest

from storypipe.align import map_words
from storypipe.cli import main
from storypipe.director import make_plan
from storypipe.episode import load_episode
from storypipe.errors import StoryPipeError
from storypipe.library import Library
from storypipe.project import Project
from storypipe.timeline import chunk_words
from storypipe.trace import Tracer, read_trace, render_markdown, summarize
from storypipe.util import inside, require_major

BT = chr(96)


def test_require_major_rejects_unknown():
    require_major({"schema_version": "2.0-draft"}, {2}, "x")
    with pytest.raises(StoryPipeError):
        require_major({"schema_version": "3.0"}, {2}, "x")
    with pytest.raises(StoryPipeError):
        require_major({}, {1}, "x")


def test_inside_blocks_traversal(tmp_path):
    with pytest.raises(StoryPipeError):
        inside(tmp_path, "../etc/passwd")
    with pytest.raises(StoryPipeError):
        inside(tmp_path, "/etc/passwd")


def test_library_index_search_validate(project):
    lib = Library(project / "library")
    assert lib.has("character/vlad/front/mouth/B")
    assert lib.search(kind="mouth", rig="bob")["total"] == 9
    v = lib.validate({"species_fangs": {"human": 0, "vampire": 2}})
    assert v["status"] == "pass", v["errors"]


def test_fang_rule_detects_wrong_count(tmp_path):
    from conftest import make_project
    root = make_project(tmp_path / "s", vampire_fangs_in_mouth=1)
    lib = Library(root / "library"); lib.write_index()
    v = lib.validate({"species_fangs": {"human": 0, "vampire": 2}})
    assert v["status"] == "fail" and any("expected 2" in e for e in v["errors"])


def test_staging_import_no_overwrite(project, tmp_path):
    lib = Library(project / "library")
    svg = tmp_path / "x.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 160"><rect width="9" height="9"/></svg>')
    st = lib.stage(project / "staging", svg, "prop", "props/box.svg",
                   {"at": ["props", "box"], "value": {"views": {"front": {"path": "props/box.svg", "viewBox": [0, 0, 120, 160], "anchor": [60, 80]}}}})
    lib.import_staged(Path(st["staged"]))
    assert Library(project / "library").has("prop/box/front")
    (project / "library/props/box.svg").write_text(svg.read_text().replace("9", "8"))
    with pytest.raises(StoryPipeError):
        lib.import_staged(Path(st["staged"]))


def test_unsafe_svg_rejected(project, tmp_path):
    lib = Library(project / "library")
    bad = tmp_path / "bad.svg"
    bad.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</' + 'script></svg>')
    with pytest.raises(StoryPipeError):
        lib.stage(project / "staging", bad, "prop", "props/bad.svg", {"at": ["props", "bad"], "value": {}})


def test_episode_canon_and_species(project):
    p = Project.load(project); lib = Library(p.path("library"), p)
    load_episode(project / "episodes/T01.json", p, lib)
    d = json.loads((project / "episodes/T01.json").read_text())
    d["cast"]["GUEST"]["species"] = "vampire"
    d["blocks"][0]["lines"][0]["text"] = "Hi."
    (project / "episodes/bad.json").write_text(json.dumps(d))
    with pytest.raises(StoryPipeError) as e:
        load_episode(project / "episodes/bad.json", p, lib)
    assert any("species" in x for x in e.value.details) and any("canon" in x for x in e.value.details)


def test_plan_substitution_recorded_and_missing_fails(project):
    p = Project.load(project); lib = Library(p.path("library"), p)
    ep, _ = load_episode(project / "episodes/T01.json", p, lib)
    plan = make_plan(ep, p, lib)
    assert plan["status"] == "planned"
    assert plan["coverage"]["substitutions_used"][0]["requested"] == "wave"
    assert plan["shots"][1]["effects"] == ["effect/lines"]
    ep["blocks"][0]["background"] = {"id": "nowhere"}
    assert make_plan(ep, p, lib)["coverage"]["missing"][0]["type"] == "background"


def test_caption_chunker_rules():
    cap = {"chunk_words": [2, 5], "standalone_words": ["EASY"], "max_chars_per_line": 28, "max_lines": 2}
    ws = [{"text": t} for t in "Want to know how to make money fast? EASY! Put a paywall on it now please friend.".split()]
    chunks = [[w["text"] for w in c] for c in chunk_words(ws, cap)]
    assert ["EASY!"] in chunks
    assert all(1 <= len(c) <= 5 for c in chunks)
    assert all(len(c) >= 2 for c in chunks if c != ["EASY!"])


def test_map_words_fails_closed():
    recog = [{"word": "hello", "start": 0.0, "end": 0.3}]
    with pytest.raises(StoryPipeError):
        map_words("hello brave new world", recog, 48000, 48000, 0.6)
    with pytest.raises(StoryPipeError):
        map_words("hello brave", recog, 48000, 48000, 0.4)
    words, rep = map_words("hello brave", recog, 48000, 48000, 0.4, unmatched="interpolate_flagged")
    assert rep["interpolated"] == ["brave"] and not words[1]["measured"]


def test_trace_records_failure(tmp_path):
    t = Tracer(tmp_path / "trace.jsonl", run_id="r")
    t.emit(kind="run_start", command=["x"], engine={"version": "0"})
    with t.step("a", "ok", "m.f") as r:
        r["warnings"] = ["w1"]
    with pytest.raises(ValueError):
        with t.step("a", "boom", "m.g"):
            raise ValueError("nope")
    ev = read_trace(tmp_path / "trace.jsonl")
    s = summarize(ev)
    assert s["stages"]["a"]["failed"] == 1 and s["warnings"][0]["warning"] == "w1"
    md = render_markdown(ev)
    assert BT + "m.g" + BT in md and "nope" in md and "\\" + BT not in md


def test_produce_end_to_end_with_trace_and_cache(project, no_ml, capsys):
    from storypipe.produce import Production
    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", res["error"]
    run = Path(res["run"])
    for f in ("trace.jsonl", "production_log.md", "production_report.md", "provenance.json", "review.json", "timeline.json",
              "review/storyboard.png", "review/contact_sheet.png", "environment.json", "run_manifest.json", "inputs/inputs.json"):
        assert (run / f).is_file(), f
    assert Path(res["bundle"]).is_file()
    v = json.loads((run / "verify.json").read_text())
    assert v["status"] == "pass", v["checks"]
    assert v["fps"] == 24 and (v["width"], v["height"]) == (540, 960)
    prov = json.loads((run / "provenance.json").read_text())
    assert prov["engine"]["version"] and prov["coverage"]["substitutions_used"]
    assert prov["characters"]["HOST"]["character_id"] == "host" and prov["voice_registry"]["GUEST"]["voice_id"] == "guest.en"
    tl = json.loads((run / "timeline.json").read_text())
    assert tl["total_frames"] * tl["samples_per_frame"] == tl["total_samples"]
    assert any(c["words"] == ["BOOM!"] for c in tl["captions"])
    ev = read_trace(run / "trace.jsonl")
    stages = {e["stage"] for e in ev if e.get("kind") == "step"}
    assert {"validate", "plan", "voice", "align", "compile", "render", "mix", "encode", "verify", "review", "provenance"} <= stages
    assert all("engine" in e and "function" in e for e in ev if e.get("kind") == "step")
    res2 = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res2["status"] == "ok" and res2["run"] != res["run"] and res2["production_id"] == res["production_id"]
    last = read_trace(Path(res2["run"]) / "trace.jsonl")
    reasons = {(e["stage"], e["step"]): e["reason"] for e in last if e.get("kind") == "step"}
    assert reasons[("voice", "L1")] == "cache_hit" and reasons[("encode", "h264_aac_faststart")] == "cache_hit"
    assert reasons[("render", "S1")] == "cache_hit"
    capsys.readouterr()
    assert main(["log", str(run), "--json", "--steps", "--stage", "voice"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and len(out["steps"]) == 3
    assert main(["review", str(run), "--json"]) == 0
    rv = json.loads(capsys.readouterr().out)
    assert rv["frames"] and rv["checklist"] and rv["timings"]


def test_cli_json_envelopes(project, capsys):
    assert main(["version", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["engine"]["name"] == "storypipe"
    assert main(["assets", "search", "mouth", "--rig", "bob", "--project", str(project), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 9
    assert main(["plan", str(project / "episodes/T01.json"), "--project", str(project), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["until"] == "plan"
    assert main(["review", "nope", "--project", str(project), "--json"]) == 1
