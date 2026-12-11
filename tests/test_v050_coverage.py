"""StoryPipe 0.5.0: coverage stages (executed / visible / correct target / kind match / components / human stages)."""
from __future__ import annotations

from storypipe.coverage import apply_visibility


def _cov(kind, channels, components=None, vis_on=True, on_target=True):
    evs = [{"shot_id": "S", "index": i, "channel": c, "value": "x", "requested": None, "substituted": False} for i, c in enumerate(channels)]
    cov = {"items": [{"block": "B", "id": "A1", "text": "t", "kind": kind, "required": True, "state": "realized", "reason": None,
                      "events": evs, "components": components or []}], "uncovered_direction_text": [], "dangling_action_refs": []}
    vis = {("S", i): {"visible": vis_on, "changed_ratio": 0.1, **({"on_target": on_target} if c != "cut" else {})} for i, c in enumerate(channels)}
    return cov, vis


def test_a_jump_does_not_realise_an_expression():
    cov, vis = _cov("expression", ["body"])
    out = apply_visibility(cov, vis)
    it = out["items"][0]
    assert it["stages"]["visible_change"] is True and it["stages"]["kind_match"] is False
    assert it["state"] == "realized_wrong_kind" and out["status"] == "fail"


def test_expression_event_realises_expression_and_human_stages_stay_pending():
    cov, vis = _cov("expression", ["expression", "body"])
    out = apply_visibility(cov, vis)
    it = out["items"][0]
    assert it["state"] == "realized_visible" and it["stages"]["kind_match"] is True
    assert it["stages"]["recognizable"] == "pending_human" and it["stages"]["final_approval"] == "pending_human"
    assert out["status"] == "pass" and "B/A1" in out["human_review_pending"]
    assert any("human review pending" in b for b in out["final_approval_blockers"])


def test_components_are_checked_separately():
    cov, vis = _cov("gesture", ["pose"], components=["hand", "expression"])
    out = apply_visibility(cov, vis)
    it = out["items"][0]
    assert it["stages"]["components"] == {"hand": True, "expression": False}
    assert it["state"] == "realized_wrong_kind"


def test_change_on_the_wrong_character_fails():
    cov, vis = _cov("pose", ["pose"], on_target=False)
    out = apply_visibility(cov, vis)
    assert out["items"][0]["state"] == "realized_off_target" and out["status"] == "fail"


def test_visual_review_signoff_fills_human_stages():
    cov, vis = _cov("pose", ["pose"])
    rv = {"A1": {"recognizable": True, "staged_correctly": True, "artistic_review": True, "final_approval": True}}
    out = apply_visibility(cov, vis, rv)
    assert out["human_review_pending"] == []
    assert not any("human review" in b for b in out["final_approval_blockers"])


def test_contract_35_accepts_visual_review_and_components():
    import json
    from pathlib import Path
    import jsonschema
    from storypipe.contract import load_schema
    ep = json.loads((Path(__file__).parents[1] / "examples/two_hander.plan.json").read_text())
    ep["schema_version"] = "3.5"
    b = ep["blocks"][0]
    b["actions"] = [{"id": "A1", "text": "smiles and points", "kind": "gesture", "components": ["expression", "hand"]}]
    ep["visual_review"] = {"A1": {"recognizable": "pass", "staged_correctly": "pending_human", "by": "reviewer"}}
    v = jsonschema.Draft202012Validator(load_schema("episode_plan"))
    assert not list(v.iter_errors(ep))
    ep["visual_review"]["A1"]["recognizable"] = "maybe"
    assert list(v.iter_errors(ep))
