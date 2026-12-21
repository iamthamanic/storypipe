"""Loading one series must never share mutable defaults with another."""
from storypipe.project import PROJECT_FILE, Project
from storypipe.util import save_json


def test_series_switch_isolates_defaults(tmp_path):
    a, b = tmp_path / "first", tmp_path / "second"
    for folder in (a, b):
        save_json(folder / PROJECT_FILE, {"schema_version": "1.0", "name": folder.name,
                                          "paths": {"library": "lib"}})
    first = Project.load(a)
    first.data["director"]["cameras"]["local"] = {"mode": "world"}
    first.data["safe_area"]["caption_box"][0] = -1
    first.data["voice_policy"]["allow_remote"] = True
    for root in (b, a):
        data = Project.load(root).data
        assert data["director"]["cameras"] == {}
        assert data["safe_area"]["caption_box"][0] >= 0
        assert data["voice_policy"]["allow_remote"] is False
