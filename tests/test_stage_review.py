import hashlib
import json

import pytest

from storypipe.procedural.hand import build_bones, fk, open_pose
from storypipe.stage_review import CameraSpec, import_clip, room, tabletop


def read(frames=2, fps=24, digest=None, poses=("rest",)):
    raw = json.dumps({
        "clips": {"a": {"keys": [{"pose":"rest", "frames":frames}], "loop":False}},
        "events": [{"channel":"clip", "value":"a", "action":"x", "at":{"edge":"start"}}],
        "actions": [{"id":"x"}], "review":{"fps":24}
    }).encode()
    return import_clip(raw, digest or hashlib.sha256(raw).hexdigest(), poses, fps, "actor", "cue")


def test_binding():
    result = read()
    assert result["events"][0]["at"] == {"line_id":"cue", "edge":"start"}
    assert result["events"][0]["target"] == "actor"
    assert result["review"]["status"] == "needs_review"


@pytest.mark.parametrize("bad", [{"frames":0},{"frames":True},{"fps":30},{"digest":"bad"},{"poses":()}])
def test_bad_input(bad):
    with pytest.raises(ValueError):
        read(**bad)


def test_door_collision_and_no_space():
    spec = dict(mm=[1500,2400,500], grid=100, openings=[["door",0,0,500,2000]],
                items=[[n,"table",500,750,500,0,0,"red"] for n in "ab"])
    assert room(spec) == room(spec)
    assert room(spec)["anchors_mm"] == {"a":[750,750,250],"b":[1250,750,250]}
    spec["items"].append(["c","chair",500,400,500,0,0,"red"])
    with pytest.raises(ValueError, match="no space"):
        room(spec)
    spec["openings"].append(["window",300,900,300,400])
    with pytest.raises(ValueError, match="opening"):
        room(spec)


@pytest.mark.parametrize("side", ["left","right"])
@pytest.mark.parametrize("dy,ok", [(0,True),(-.005,False),(.005,False)])
def test_support(side,dy,ok):
    hand = fk(build_bones(side=side), open_pose(), wrist_xyz=(0,.049626+dy,0))
    for eye in [(0,0,.5),(.4,0,.4),(.5,0,0)]:
        camera = CameraSpec(eye=eye, ortho_half_w=.25, ortho_half_h=.25)
        data = tabletop(hand,(0,0,0),1,1,camera)
        assert data["touch"] is ok
        assert min(data["gap_mm"].values()) == pytest.approx(dy*1000, abs=.001)
        with pytest.raises(ValueError):
            tabletop(hand,(0,0,0),.02,1,camera)
