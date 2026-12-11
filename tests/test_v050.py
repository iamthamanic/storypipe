"""StoryPipe 0.5.0: hand over-layer (fingers in front of a held prop)."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import SVG, w
from test_v04 import _ep04, rig4  # noqa: F401  (fixture)


def _grip_rig(root: Path):
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    r = m["rigs"]["puppet"]
    w(lib / "rigs/puppet/hand_grip.svg", SVG.format(vb="-30 -30 60 60", body='<g><path id="palm" d="M-6 0 L6 0 L6 12 L-6 12 Z" fill="#c9a"/></g>'
                                                     '<g id="over"><path id="fingers" d="M-6 12 L6 12 L6 18 L-6 18 Z" fill="#a78"/></g>'))
    r["hands"]["grip"] = "rigs/puppet/hand_grip.svg"
    r["poses"]["neutral"] = {"hands": {"right_hand": "grip"}}
    (lib / "manifest.json").write_text(json.dumps(m))
    from storypipe.library import Library
    Library(lib).write_index()


def _frame_svg(root, path, frame=1):
    from storypipe.compose import compose_svg, frame_camera
    from storypipe.library import Library
    from storypipe.produce import Production
    from storypipe.project import Project
    from storypipe.timeline import frame_state
    res = Production(root, path, preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    run = Path(res["run"])
    tl, plan = json.loads((run / "timeline.json").read_text()), json.loads((run / "plan.json").read_text())
    p = Project.load(root)
    lib = Library(root / "library", p)
    st = frame_state(tl, plan, frame)
    es, cam = frame_camera(plan["shots"][0], st, p, lib, {}, tl=tl, plan=plan)
    return compose_svg(es, st, cam, p, lib, None)


def test_held_prop_fingers_are_drawn_in_front_of_the_prop(rig4, no_ml):  # noqa: F811
    _grip_rig(rig4)
    svg = _frame_svg(rig4, _ep04(rig4))
    order = [e.get("id") for e in ET.fromstring(svg).iter() if e.get("id")]
    prop = next(i for i, x in enumerate(order) if x.endswith("_prop"))
    over = [i for i, x in enumerate(order) if x.endswith("right_hand_over")]
    palm = [i for i, x in enumerate(order) if x == "palm"]
    assert over and palm, order
    assert palm[0] < prop < over[0]


def test_over_layer_stays_with_the_hand_when_nothing_is_held(rig4, no_ml):  # noqa: F811
    _grip_rig(rig4)
    path = _ep04(rig4)
    ep = json.loads(path.read_text())
    ep["blocks"][0]["props"] = [{"id": "cup"}]
    path.write_text(json.dumps(ep))
    svg = _frame_svg(rig4, path)
    root = ET.fromstring(svg)
    parents = {c: q for q in root.iter() for c in q}
    over = next(e for e in root.iter() if (e.get("id") or "").endswith("right_hand_over"))
    node, inside_hand = over, False
    while node in parents:
        node = parents[node]
        if (node.get("id") or "").endswith("_right_hand"):
            inside_hand = True
    assert inside_hand


def test_limb_foreshortening_scales_segments_and_validates():
    import xml.etree.ElementTree as ET
    from storypipe import rigmotion as rm
    ns = "http://www.w3.org/2000/svg"
    g = ET.fromstring(f'<g xmlns="{ns}"><path d="M0 0 L0 40 L0 80"/></g>')
    old, new, ang = rm._rewrite_limb(g, 0.0, 0.0, 1.0, 0.5)
    assert old == (0.0, 80.0) and abs(new[1] - 60.0) < 0.2
    spec = rm.blend({"limbs": {"a": {"shoulder": 0, "elbow": 0}}}, {"limbs": {"a": {"shoulder": 10, "elbow": 0, "reach": 0.5}}}, 0.5)
    assert abs(spec["limbs"]["a"]["reach"] - 0.75) < 1e-9
    rig = {"skeleton": {"limbs": {"a": {"hand": "h"}}}, "poses": {"p": {"limbs": {"a": {"shoulder": 5, "reach": 5.0}}}}}
    assert any("reach" in e for e in rm.validate_rig(rig))
