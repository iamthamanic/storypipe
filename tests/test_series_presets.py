import pytest
from storypipe.contract import capabilities
from storypipe.errors import StoryPipeError
from storypipe.presets import bind
from storypipe.project import Project, PROJECT_FILE
from storypipe.util import load_json, save_json


def sample():
    return {"id": "custom", "version": "1.0.0", "requires": ["part_rig"],
            "profiles": {"production": {"id": "wide", "version": "1.1.0",
                                        "settings": {"format": {"width": 1920, "height": 1080}}},
                         "style": {"id": "ink", "version": "2.0.0",
                                   "settings": {"captions": {"color": "#ffffff"}}}}}


def test_preset_freeze_and_override(project, tmp_path):
    p = project / PROJECT_FILE
    doc = load_json(p)
    doc["format"] = {"width": 1440}
    doc.pop("captions", None)
    source = sample()
    locked = bind(doc, source)
    source["profiles"].clear()
    save_json(p, locked)
    active = Project.load(project)
    assert active.fmt["width"] == 1440 and active.fmt["height"] == 1080
    assert active.data["captions"]["color"] == "#ffffff"
    assert capabilities(active)["series_preset"]["profiles"]["style"] == "ink@2.0.0"
    snap = tmp_path / "saved"
    save_json(snap / "files" / PROJECT_FILE, locked)
    save_json(p, doc)
    assert Project.load(project, snapshot=snap).data == active.data
    assert "series_preset" not in Project.load(project).data


def test_reject_modified_bundle(project):
    p = project / PROJECT_FILE
    doc = bind(load_json(p), sample())
    doc["series_preset"]["version"] = "2.0.0"
    save_json(p, doc)
    with pytest.raises(StoryPipeError, match="rebind"):
        Project.load(project)


@pytest.mark.parametrize("change", [
    lambda b: b.update(requires=["unsupported"]),
    lambda b: b.update(version="latest"),
    lambda b: b["profiles"]["style"].update(settings={"tools": {"python": "other"}}),
    lambda b: b["profiles"].update(typo={}),
])
def test_invalid_profile(change):
    preset = sample()
    change(preset)
    with pytest.raises(StoryPipeError, match="PRESET_INVALID"):
        bind({}, preset)


def modern(wide):
    b = sample()
    b.update(schema_version="1.0", id="landscape" if wide else "portrait",
             modules={"auto_blink": not wide, "transition_fx": not wide})
    profiles = b["profiles"]
    if not wide:
        profiles["production"] = {"id": "tall", "version": "1.0.0",
                                  "settings": {"format": {"width": 1080, "height": 1920}}}
    profiles["animation"] = {"id": "motion", "version": "1.0.0",
                             "settings": {"blink": {"interval_frames": 18}}}
    profiles["render"] = {"id": "output", "version": "1.0.0", "settings": {"encode": {"crf": 17}}}
    return b


@pytest.mark.parametrize("wide", [False, True])
def test_modules_affect_actual_plan_and_timeline(project, wide):
    from storypipe.director import make_plan
    from storypipe.library import Library
    from storypipe.timeline import compile_timeline
    p = project / PROJECT_FILE
    doc = load_json(p)
    doc["director"].pop("blink")
    save_json(p, bind(doc, modern(wide)))
    active = Project.load(project)
    assert active.fmt["width"] == (1920 if wide else 1080)
    assert active.data["director"]["blink"]["interval_frames"] == 18
    lib = Library(project / "library")
    lib.write_index()
    plan = make_plan(load_json(project / "episodes/T01.json"), active, lib)
    assert plan["shots"][1]["effects"] == ([] if wide else ["effect/lines"])
    shot = dict(plan["shots"][0], events=[], captions=[])
    plan["shots"] = [shot]
    tl = compile_timeline(plan, {"L1": {"samples": 240000, "text": "Test"}},
                          {"L1": {"words": [dict(start_sample=0, end_sample=240000, measured=True)],
                                  "mouth_cues": []}}, active)
    assert bool(tl["blinks"]) == (not wide)


@pytest.mark.parametrize("change", [
    lambda b: b.update(schema_version="2.0"),
    lambda b: b.update(requires=["auto_blink"]),
    lambda b: b["modules"].update(auto_blink="false"),
    lambda b: b["modules"].update(unknown=True),
    lambda b: b["profiles"].pop("style"),
    lambda b: b["profiles"]["animation"]["settings"]["blink"].update(interval_frames=0),
    lambda b: b["profiles"]["render"]["settings"].update(director={"blink": {}}),
    lambda b: b["profiles"]["production"]["settings"]["format"].update(width=-1),
])
def test_invalid_modern(change):
    b = modern(True)
    change(b)
    with pytest.raises(StoryPipeError, match="PRESET_INVALID"):
        bind({}, b)


def test_run_record_and_replay(project):
    from storypipe.produce import Production
    from storypipe.presets import resolved_record
    p = project / PROJECT_FILE
    doc = load_json(p)
    save_json(p, bind(doc, modern(True)))
    prod = Production(project, project / "episodes/T01.json")
    prod.snapshot_inputs()
    inputs = prod.run_dir / "inputs"
    save_json(p, bind(doc, modern(False)))
    frozen = Project.load(project, snapshot=inputs)
    record = load_json(inputs / "resolved_preset.json")
    assert record == resolved_record(frozen.data)
    assert record["effective"]["director"]["transition_effects"] == {}
    assert record["sha256"] != resolved_record(Project.load(project).data)["sha256"]
    assert "voice_providers" not in record["effective"]


def test_schema_and_runtime_agree():
    from jsonschema import Draft202012Validator
    from storypipe.contract import load_schema
    from storypipe.presets import AVAILABLE, MODULES
    schema = load_schema("series_preset")
    validator = Draft202012Validator(schema)
    assert set(schema["properties"]["requires"]["items"]["enum"]) == AVAILABLE
    assert set(schema["properties"]["modules"]["required"]) == MODULES
    b = modern(False)
    validator.validate(b)
    b["profiles"]["production"]["settings"]["format"]["widht"] = 480
    assert not validator.is_valid(b)
    with pytest.raises(StoryPipeError, match="PRESET_INVALID"):
        bind({}, b)


def test_module_switches_independent(project):
    b = modern(False)
    b["modules"]["transition_fx"] = False
    file = project / PROJECT_FILE
    doc = load_json(file)
    save_json(file, bind(doc, b))
    active = Project.load(project)
    assert capabilities(active)["series_preset"]["modules"] == {"auto_blink": True, "transition_fx": False}
    assert not active.data["director"]["transition_effects"]
    save_json(file, doc)
    assert Project.load(project).data["director"]["transition_effects"] == {"punch_in": ["lines"]}


def test_missing_bundle_is_not_legacy(project):
    file = project / PROJECT_FILE
    doc = bind(load_json(file), modern(True))
    del doc["series_preset"]
    save_json(file, doc)
    with pytest.raises(StoryPipeError, match="preset missing"):
        Project.load(project)


def test_documented_cli_and_protected_output(project, monkeypatch, tmp_path):
    import json
    from pathlib import Path
    from storypipe.presets import main
    docs = (Path(__file__).resolve().parents[1] / "docs/SERIES_PRESETS.md").read_text()
    source = tmp_path / "source.json"
    save_json(source, json.loads(docs.split("```json")[1].split("```")[0]))
    target = tmp_path / "bound.json"
    monkeypatch.setattr("sys.argv", ["presets", str(project / PROJECT_FILE), str(source), str(target)])
    main()
    before = target.read_bytes()
    assert load_json(target)["series_preset"] == load_json(source)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code != 0 and target.read_bytes() == before
