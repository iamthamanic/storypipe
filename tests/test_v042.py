"""StoryPipe 0.4.2: prop state carries across the shots of one block (and does not leak into another block)."""
from __future__ import annotations

from storypipe.interact import prop_states


def _shot(sid, block):
    return {"shot_id": sid, "block_id": block, "props": [{"requested": "cup", "held_by": {"actor": "p", "anchor": "face"}}]}


def _tl():
    ev = lambda sid, v, a, b: {"shot_id": sid, "channel": "prop", "target": "cup", "value": v, "start_frame": a, "end_frame": b, "index": 0}
    return {"events": [ev("S1", "hold:p:right_hand", 5, 10)],
            "shots": [{"shot_id": "S1", "start_frame": 0, "end_frame": 10}, {"shot_id": "S2", "start_frame": 10, "end_frame": 20},
                      {"shot_id": "S3", "start_frame": 20, "end_frame": 30}]}


def test_prop_taken_in_shot_one_stays_in_hand_in_shot_two():
    shots = [_shot("S1", "B1"), _shot("S2", "B1"), _shot("S3", "B2")]
    plan = {"shots": shots, "director": {}}
    row = lambda iid, F: {"actor": iid, "frame": F}
    st2 = prop_states(_tl(), plan, shots[1], 15, row)["cup"]
    assert st2["mode"] == "held" and st2["anchor"] == "right_hand"
    st3 = prop_states(_tl(), plan, shots[2], 25, row)["cup"]  # next block starts from its own held_by
    assert st3["anchor"] == "face"
    st1 = prop_states(_tl(), plan, shots[0], 2, row)["cup"]
    assert st1["anchor"] == "face"
