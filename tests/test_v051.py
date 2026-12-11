"""StoryPipe 0.5.1 regression tests for the two bugs documented in the 0.5.0 / KATULU r4 delivery:
1. re-holding a hidden prop (hide -> hold) at an insert cut crashed the live prop focus / prop placement (KeyError 'from');
2. the target-coverage stage counted the changed pixels of a visible hand that leaves the actor's static rest-pose body
   box as 'off target' (false realized_off_target)."""
from __future__ import annotations

import json
from pathlib import Path

from test_v04 import _ep04, rig4  # noqa: F401  (fixture)


def _rehold_at_insert(root: Path) -> Path:
    """minimal repro: guest holds the cup, hides it, re-holds it at the frame where the shot cuts to an insert."""
    pj = json.loads((root / "storypipe.project.json").read_text())
    pj["director"]["cameras"]["ins"] = {"mode": "prop", "prop_height": 600, "prop_center_y": 900}
    (root / "storypipe.project.json").write_text(json.dumps(pj))
    path = _ep04(root)
    ep = json.loads(path.read_text())
    b = ep["blocks"][0]
    b["actions"] = [{"id": "H1", "text": "guest pockets the cup", "kind": "prop"},
                    {"id": "H2", "text": "guest pulls the cup out again", "kind": "prop"},
                    {"id": "C1", "text": "insert on the cup", "kind": "camera"}]
    s2 = b["shots"][1]
    s2["events"] = [{"at": {"line_id": "L2", "edge": "start"}, "channel": "prop", "target": "cup", "value": "hide", "action": "H1"},
                    {"at": {"line_id": "L2", "edge": "start", "offset_frames": 3}, "channel": "prop", "target": "cup",
                     "value": "hold:g:right_hand", "action": "H2"}]
    s2["cuts"] = [{"at": {"line_id": "L2", "edge": "start", "offset_frames": 3}, "camera": "ins", "action": "C1"}]
    b["shots"][0]["events"] = [e for e in b["shots"][0]["events"] if e.get("channel") != "look"]
    path.write_text(json.dumps(ep))
    return path


def test_rehold_hidden_prop_at_insert_cut_renders(rig4, no_ml):  # noqa: F811
    from storypipe.produce import Production
    res = Production(rig4, _rehold_at_insert(rig4), preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    run = Path(res["run"])
    tl, plan = json.loads((run / "timeline.json").read_text()), json.loads((run / "plan.json").read_text())
    from storypipe.timeline import frame_state
    from storypipe.interact import prop_states  # noqa: F401
    cut = next(c for c in tl["cuts"] if c["camera"] == "ins")
    st = frame_state(tl, plan, cut["start_frame"])
    ps = st["props"]["cup"]
    # a prop that was hidden appears in the hand: no flight from an invisible origin
    assert ps["mode"] == "held" and "tween" not in ps, ps

def _tight_box_point(root: Path) -> Path:
    """minimal repro: the rig's static body box covers only the lower body; the guest raises a pointing arm out of it."""
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    m["rigs"]["puppet"]["body_box"] = [110, 230, 190, 434]
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()
    path = _ep04(root)
    ep = json.loads(path.read_text())
    b = ep["blocks"][0]
    b["props"] = []
    b["direction"] = "Guest points up."
    b["actions"] = [{"id": "P1", "text": "guest points up", "kind": "pose"}]
    b["shots"][0]["events"] = [{"at": {"line_id": "L1", "edge": "start"}, "channel": "pose", "target": "g", "value": "point_up",
                                "action": "P1", "duration_frames": 12}]
    b["shots"][1]["events"] = []
    b["shots"][1].pop("cuts", None)
    path.write_text(json.dumps(ep))
    return path


def _coverage(root, path):
    from storypipe.produce import Production
    res = Production(root, path, preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    ac = json.loads((Path(res["run"]) / "review/action_coverage.json").read_text())
    return ac


def test_visible_hand_outside_the_static_body_box_is_on_target(rig4, no_ml):  # noqa: F811
    ac = _coverage(rig4, _tight_box_point(rig4))
    it = next(i for i in ac["items"] if i["id"] == "P1")
    ev = [v for v in ac["event_visibility"] if v.get("channel") == "pose"]
    assert it["state"] == "realized_visible", json.dumps(ev)
    assert all(v.get("on_target") is True for v in ev), json.dumps(ev)
