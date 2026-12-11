"""StoryPipe 0.4.3/0.4.4: actor-level events are measured against the target's head size (changed pixels / head-box area),
so small eye or thumb changes of small figures count; events that restate the default stay invisible."""
from __future__ import annotations

import json
from pathlib import Path

from conftest import SVG, w
from test_v04 import _ep04, rig4  # noqa: F401  (fixture)


def _add_squint(root: Path):
    lib = root / "library"
    m = json.loads((lib / "manifest.json").read_text())
    for angle, a in m["rigs"]["puppet"]["angles"].items():
        wrap = None if angle == "front" else "translate(300 0) scale(-1 1)"
        inner = '<g transform="translate(65 17) scale(0.88)"><ellipse id="eye" cx="70" cy="80" rx="10" ry="2"/></g>'
        rel = f"rigs/puppet/{angle}/eyes_squint.svg"
        w(lib / rel, SVG.format(vb="0 0 300 460", body=inner if not wrap else f'<g transform="{wrap}">{inner}</g>'))
        a["eyes"]["squint"] = rel
    (lib / "manifest.json").write_text(json.dumps(m, indent=1))
    from storypipe.library import Library
    Library(lib).write_index()


def test_expression_change_is_measured_in_head_box(rig4, no_ml):  # noqa: F811
    from storypipe.produce import Production
    _add_squint(rig4)
    path = _ep04(rig4)
    ep = json.loads(path.read_text())
    b = ep["blocks"][0]
    b["actions"].append({"id": "E1", "text": "guest squints", "kind": "expression"})
    b["shots"][0]["events"].append({"at": {"line_id": "L1", "edge": "start"}, "channel": "expression", "target": "g",
                                    "value": "squint", "action": "E1", "duration_frames": 10})
    path.write_text(json.dumps(ep))
    res = Production(rig4, path, preview=True).run()
    assert res["status"] == "ok", json.dumps(res.get("error"))
    ac = json.loads((Path(res["run"]) / "review/action_coverage.json").read_text())
    v = [x for x in ac["event_visibility"] if x["channel"] == "expression" and x["value"] == "squint"][0]
    assert "actor_changed_ratio" in v and v["actor_changed_ratio"] > v["changed_ratio"], v
    assert v["visible"] is True, v
    assert {i["id"]: i["state"] for i in ac["items"]}["E1"] == "realized_visible"


def test_redundant_expression_event_stays_invisible(rig4, no_ml):  # noqa: F811
    from storypipe.produce import Production
    path = _ep04(rig4)
    ep = json.loads(path.read_text())
    b = ep["blocks"][0]
    b["actions"].append({"id": "E2", "text": "guest keeps a neutral face", "kind": "expression"})
    b["shots"][0]["events"].append({"at": {"line_id": "L1", "edge": "start"}, "channel": "expression", "target": "g",
                                    "value": "neutral", "action": "E2", "duration_frames": 10})
    path.write_text(json.dumps(ep))
    res = Production(rig4, path, preview=True).run()
    ac = json.loads((Path(res["run"]) / "review/action_coverage.json").read_text())
    assert {i["id"]: i["state"] for i in ac["items"]}["E2"] == "realized_not_visible"
