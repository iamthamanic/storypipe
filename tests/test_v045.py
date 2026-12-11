"""StoryPipe 0.4.5: emotional mouth sets. Lip-sync keeps the viseme; the actor's current expression picks a mouth set drawn
for that emotion (rig mouth_set_for), so a manic mouth and a bored mouth differ while both still lip-sync."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import SVG, w


def _add_set(root: Path, rig="vlad", visemes="XABCDEFGH", fangs=True, mapping=None):
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    vs = {}
    for v in visemes:
        rel = f"rigs/{rig}/front/mouth_wide_{v}.svg"
        body = '<ellipse id="wide" cx="150" cy="150" rx="40" ry="22" fill="#422"/>'
        if fangs and v in "BCDEGH":
            body += '<path id="fang_left" d="M138 145 l4 8 l4 -8z" fill="#fff"/><path id="fang_right" d="M156 145 l4 8 l4 -8z" fill="#fff"/>'
        w(lib / rel, SVG.format(vb="0 0 300 460", body=body))
        vs[v] = rel
    m["rigs"][rig]["angles"]["front"]["mouth_sets"] = {"wide": vs}
    m["rigs"][rig]["mouth_set_for"] = mapping if mapping is not None else {"happy": "wide"}
    (lib / "manifest.json").write_text(json.dumps(m, indent=1))
    from storypipe.library import Library
    Library(lib).write_index()
    return Library(lib)


def test_mouth_sets_are_indexed_and_validated(project):
    lib = _add_set(project)
    assert lib.has("character/vlad/front/mouthset/wide/A")
    assert lib.get("character/vlad/front/mouthset/wide/D")["kind"] == "mouth"
    assert lib.validate()["status"] == "pass", lib.validate()["errors"]


@pytest.mark.parametrize("kw,needle", [({"visemes": "XAB"}, "misses visemes"), ({"fangs": False}, "visible fang ids"),
                                       ({"mapping": {"happy": "nope"}}, "no view defines mouth set")])
def test_bad_mouth_sets_fail_validation(project, kw, needle):
    lib = _add_set(project, **kw)
    v = lib.validate()
    assert v["status"] == "fail" and any(needle in e for e in v["errors"]), v["errors"]


def test_mouth_asset_id_follows_expression_with_fallback(project):
    from storypipe.compose import mouth_asset_id
    lib = _add_set(project)
    rig = lib.rig("vlad")
    pre = "character/vlad/front"
    assert mouth_asset_id(rig, pre, "happy", "D", lib) == f"{pre}/mouthset/wide/D"
    assert mouth_asset_id(rig, pre, "neutral", "D", lib) == f"{pre}/mouth/D"
    assert mouth_asset_id(lib.rig("bob"), "character/bob/front", "happy", "D", lib) == "character/bob/front/mouth/D"


def test_rendered_mouth_changes_with_expression_while_lip_sync_runs(project, no_ml):
    from storypipe.compose import compose_svg, frame_camera
    from storypipe.library import Library
    from storypipe.produce import Production
    from storypipe.project import Project
    from storypipe.timeline import frame_state
    _add_set(project)
    res = Production(project, project / "episodes/T01.json", preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    run = Path(res["run"])
    tl = json.loads((run / "timeline.json").read_text())
    plan = json.loads((run / "plan.json").read_text())
    proj = Project.load(project)
    lib = Library(project / "library", proj)
    seen = {}
    for f in range(tl["total_frames"]):
        st = frame_state(tl, plan, f)
        if st.get("black"):
            continue
        row = next((r for r in st["actors"] if r["instance_id"] == "h"), None)
        if row is None or row["viseme"] == "X":
            continue
        sh, cam = frame_camera(plan["shots"][st["shot_index"]], st, proj, lib, {})
        ids = {e.get("id") or "" for e in ET.fromstring(compose_svg(sh, st, cam, proj, lib, None)).iter()}
        seen.setdefault(row["mood"], any(i.endswith("wide") for i in ids))
    assert seen.get("happy") is True, seen
    assert seen.get("neutral") is False, seen
