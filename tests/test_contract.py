import json
from pathlib import Path

import pytest

from storypipe.cli import main
from storypipe.contract import SCHEMAS, capabilities, load_schema
from storypipe.episode import validate_plan_doc
from storypipe.importers import from_episode_v2
from storypipe.library import Library
from storypipe.preflight import preflight
from storypipe.project import Project

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_all_schemas_load_and_are_valid():
    import jsonschema
    for name in SCHEMAS:
        jsonschema.Draft202012Validator.check_schema(load_schema(name))


def test_rejects_unknown_major_and_points_to_import(project):
    d = json.loads((project / "episodes/T01.json").read_text())
    d["schema_version"] = "4.0"
    errs, _ = validate_plan_doc(d)
    assert errs and "unsupported major" in errs[0]
    d["schema_version"] = "2.0-draft"
    assert "storypipe import" in validate_plan_doc(d)[0][0]


def test_schema_rejects_estimated_times(project):
    d = json.loads((project / "episodes/T01.json").read_text())
    d["blocks"][0]["shots"][0]["draft_start_s"] = 1.2
    errs, _ = validate_plan_doc(d)
    assert any("draft_start_s" in e for e in errs)


def test_caption_ranges_and_anchor_validation(project):
    d = json.loads((project / "episodes/T01.json").read_text())
    d["blocks"][0]["shots"][1]["captions"] = [{"word_start": 0, "word_end": 2}]
    d["blocks"][0]["shots"][0]["events"][0]["at"]["word_index"] = 9
    errs, _ = validate_plan_doc(d)
    assert any("caption" in e for e in errs) and any("word_index" in e for e in errs)


def test_import_v2_roundtrip():
    v2 = {"schema_version": "2.0-draft", "episode_id": "X1", "title": "t", "blocks": [{"id": "B1", "background": "room", "props": ["cup"],
          "actors": [{"id": "a", "role": "HOST", "rig": "vlad", "species": "vampire", "angle": "front", "x": 0.5, "ground_y": 0.8, "scale": 1}],
          "lines": [{"id": "L1", "speaker": "HOST", "text": "Hi there.", "after_pause_ms": 100}],
          "shots": [{"id": "S1", "line_id": "L1", "camera": "wide", "draft_start_s": 0.0, "draft_end_s": 1.0}]}]}
    plan, report = from_episode_v2(v2)
    assert validate_plan_doc(plan)[0] == []
    assert plan["blocks"][0]["actors"][0]["position"] == [0.5, 0.8]
    assert any("estimated times" in r for r in report)


def test_preflight_statuses(project):
    p = Project.load(project); lib = Library(p.path("library"), p)
    ep = json.loads((project / "episodes/T01.json").read_text())
    ep["blocks"][0]["props"].append({"id": "lamp"})
    res = preflight(ep, p, lib)
    st = {r["requirement"]: r["status"] for r in res["items"]}
    assert st["character/vlad/front/base"] == "present"
    assert st["pose/vlad/front/wave"] == "compatible"
    assert st["prop/lamp/front"] == "missing" and not res["render_ready"]
    assert st["effect/lines"] == "present"


def test_capabilities_and_cli(project, capsys):
    caps = capabilities()
    assert "cut_to_black" in caps["event_channels"] and caps["accepted_majors"]["episode_plan"] == [3]
    assert main(["contract", "capabilities", "--project", str(project), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "vlad" in out["library"]["rigs"]
    assert main(["contract", "validate", str(project / "episodes/T01.json"), "--project", str(project), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"
    assert main(["preflight", str(project / "episodes/T01.json"), "--project", str(project), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["render_ready"] is True


def test_shipped_examples_validate():
    files = sorted(EXAMPLES.glob("*.plan.json"))
    assert files
    for f in files:
        assert validate_plan_doc(json.loads(f.read_text()))[0] == [], f
