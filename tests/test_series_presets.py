import sys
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


def test_missing_optional_provider(monkeypatch):
    from storypipe.vectorize import trace
    monkeypatch.setitem(sys.modules, "vtracer", None)
    with pytest.raises(StoryPipeError, match="MISSING_PROVIDER"):
        trace(None)
