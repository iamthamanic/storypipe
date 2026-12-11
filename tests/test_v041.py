"""StoryPipe 0.4.1: staging never pushes a body out of frame; per-block staging override (contract 3.4)."""
from __future__ import annotations

import storypipe.compose as compose
from storypipe.director import STAGING_DEFAULTS, solve_staging

W, H = 1080, 1920


class _Lib:
    def rig(self, rig_id):
        return {"id": rig_id}


def _fake_box(a, rig, W_, H_):  # body 300 px wide at scale 1, centred on x
    half = 150 * a["scale"]
    cx = a["x"] * W_
    return (cx - half, 0, cx + half, H_)


def _crowd(n, x0=0.2, dx=0.12):
    return [{"instance_id": f"a{i}", "rig": "r", "x": x0 + i * dx, "scale": 1.0} for i in range(n)]


def test_staging_keeps_every_body_in_frame(monkeypatch):
    monkeypatch.setattr(compose, "body_box", _fake_box)
    actors = _crowd(6)
    solve_staging("B", actors, _Lib(), W, H, dict(STAGING_DEFAULTS))
    m = STAGING_DEFAULTS["margin_px"]
    for a in actors:
        x0, _, x1, _ = _fake_box(a, None, W, H)
        assert x0 >= m - 0.1 and x1 <= W - m + 0.1, a  # x is rounded to 5 decimals


def test_block_staging_override_allows_crowd_overlap(monkeypatch):
    monkeypatch.setattr(compose, "body_box", _fake_box)
    tight, loose = _crowd(5), _crowd(5)
    solve_staging("B", tight, _Lib(), W, H, dict(STAGING_DEFAULTS))
    corr = solve_staging("B", loose, _Lib(), W, H, {**STAGING_DEFAULTS, "max_overlap": 0.7})
    assert min(a["scale"] for a in loose) > min(a["scale"] for a in tight)
    assert not [c for c in corr if c["kind"] == "scale"]


def test_schema_accepts_block_staging_and_rejects_unknown_keys():
    import json
    from importlib import resources
    import jsonschema
    s = json.loads(resources.files("storypipe").joinpath("schemas/episode_plan.v3.schema.json").read_text())

    def find(o):
        if isinstance(o, dict):
            pr = o.get("properties")
            if isinstance(pr, dict) and "background" in pr and "actors" in pr:
                return o
            for v in o.values():
                r = find(v)
                if r:
                    return r
        if isinstance(o, list):
            for v in o:
                r = find(v)
                if r:
                    return r
    st = find(s)["properties"]["staging"]
    jsonschema.validate({"max_overlap": 0.6}, st)
    try:
        jsonschema.validate({"bogus": 1}, st)
    except jsonschema.ValidationError:
        pass
    else:
        raise AssertionError("unknown staging key accepted")
