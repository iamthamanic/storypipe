"""StoryPipe 0.4.6: an insert (camera mode prop) frames a held prop where the hand holds it, solved at the first frame of
the set-up whatever frame asks first; a world prop with z 'foreground' is drawn over the background foreground layer."""
from __future__ import annotations

import json
from pathlib import Path

from test_v04 import _ep04, rig4  # noqa: F401  (fixture)


def _with_insert(root: Path):
    pj = json.loads((root / "storypipe.project.json").read_text())
    pj["director"]["cameras"]["ins"] = {"mode": "prop", "prop_height": 600, "prop_center_y": 900}
    (root / "storypipe.project.json").write_text(json.dumps(pj))
    path = _ep04(root)
    ep = json.loads(path.read_text())
    ep["blocks"][0]["shots"][0]["camera"] = "ins"
    path.write_text(json.dumps(ep))
    return path


def _run(root, path):
    from storypipe.produce import Production
    res = Production(root, path, preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    run = Path(res["run"])
    return json.loads((run / "timeline.json").read_text()), json.loads((run / "plan.json").read_text())


def _ctx(root):
    from storypipe.library import Library
    from storypipe.project import Project
    p = Project.load(root)
    return p, Library(root / "library", p)


def test_insert_frames_held_prop_at_the_hand(rig4, no_ml):  # noqa: F811
    from storypipe.compose import camera, effective_shot, frame_camera, live_prop_focus
    from storypipe.timeline import frame_state
    tl, plan = _run(rig4, _with_insert(rig4))
    proj, lib = _ctx(rig4)
    W, H = proj.fmt["width"], proj.fmt["height"]
    s0 = tl["shots"][0]
    st = frame_state(tl, plan, s0["start_frame"])
    es = effective_shot(plan["shots"][0], st)
    live = live_prop_focus(es, st, proj, lib)
    assert live is not None, "held prop must have a live focus"
    _, cam = frame_camera(plan["shots"][0], st, proj, lib, {}, tl=tl, plan=plan)
    static = camera(es, proj, lib)
    assert (cam["tx"], cam["ty"], cam["zoom"]) != (static["tx"], static["ty"], static["zoom"])
    sx, sy = live["cx"] * cam["zoom"] + cam["tx"], live["cy"] * cam["zoom"] + cam["ty"]
    ox, oy = live["cx"] * static["zoom"] + static["tx"], live["cy"] * static["zoom"] + static["ty"]
    assert 0 <= sx <= W and 0 <= sy <= H, (sx, sy)
    assert abs(sx - W / 2) + abs(sy - 900) < abs(ox - W / 2) + abs(oy - 900), ((sx, sy), (ox, oy))


def test_insert_solve_does_not_depend_on_which_frame_asks_first(rig4, no_ml):  # noqa: F811
    from storypipe.compose import frame_camera
    from storypipe.timeline import frame_state
    tl, plan = _run(rig4, _with_insert(rig4))
    proj, lib = _ctx(rig4)
    s0 = tl["shots"][0]
    first = frame_camera(plan["shots"][0], frame_state(tl, plan, s0["start_frame"]), proj, lib, {}, tl=tl, plan=plan)[1]
    last = frame_camera(plan["shots"][0], frame_state(tl, plan, s0["end_frame"] - 1), proj, lib, {}, tl=tl, plan=plan)[1]
    assert first == last


def test_foreground_z_draws_world_prop_over_the_foreground_layer(project, no_ml):
    from storypipe.compose import compose_svg, frame_camera
    from storypipe.timeline import frame_state
    order = {}
    for z in (None, "foreground"):
        path = project / "episodes/T01.json"
        ep = json.loads(path.read_text())
        ep["blocks"][0]["props"] = [{"id": "cup", **({"z": z} if z else {})}]
        p2 = project / f"episodes/T01_{z}.json"
        p2.write_text(json.dumps(ep))
        tl, plan = _run(project, p2)
        proj, lib = _ctx(project)
        st = frame_state(tl, plan, 1)
        sh, cam = frame_camera(plan["shots"][st["shot_index"]], st, proj, lib, {}, tl=tl, plan=plan)
        svg = compose_svg(sh, st, cam, proj, lib, None).decode()
        cup, fg = svg.find('width="60" height="100"'), svg.find('y="1800"')
        assert cup > 0 and fg > 0
        order[z] = cup > fg
    assert order == {None: False, "foreground": True}, order
