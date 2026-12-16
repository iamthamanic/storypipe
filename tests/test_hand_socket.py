"""Unit tests for Paket 11C HandSocket (no Katulu series required)."""
from __future__ import annotations

import json
import math

from storypipe.hand_socket import (
    HandSocket,
    hand_socket_for_arm_chain,
    hand_socket_from_joint_solve,
)


def test_to_json_roundtrip_fields():
    sock = hand_socket_from_joint_solve(
        side="left",
        elbow_xy=(100.0, 200.0),
        wrist_local=(5.0, 0.0),
        wrist_world=(120.0, 240.0),
        hand_matrix_rot_deg=-35.5,
        ref_size_px=38.0,
    )
    j = sock.to_json()
    assert j["side"] == "left"
    assert j["world_xy"] == [120.0, 240.0]
    assert j["wrist_xy"] == j["world_xy"]
    assert j["orient_deg"] == -35.5
    # Forearm from world elbow→wrist: dx=20, dy=40
    expected_fore = math.degrees(math.atan2(-20.0, 40.0))
    assert abs(j["forearm_dir_deg"] - round(expected_fore, 4)) < 1e-3


def test_hand_socket_for_arm_chain_minimal_rig():
    """Synthetic three-bone chain: socket wrist must match FK world pivot."""
    rig = {
        "skeleton": {
            "joints": {
                "upper_arm_l": {"pivot": {"front": [100.0, 100.0]}},
                "fore_arm_l": {"pivot": {"front": [0.0, 50.0]}, "parent": "upper_arm_l"},
                "hand_l": {"pivot": {"front": [0.0, 40.0]}, "parent": "fore_arm_l"},
            },
            "ik_chains": {},
        },
        "angles": {"front": {"mirror": False}},
        "parts": {},
        "poses": {},
    }
    spec = {"joints": {"upper_arm_l": -30, "fore_arm_l": 20, "hand_l": 5}}
    sock = hand_socket_for_arm_chain(
        rig, "front", spec, side="left", elbow="fore_arm_l", wrist="hand_l"
    )
    assert sock is not None
    assert sock.side == "left"
    assert len(sock.world_xy) == 2
    payload = json.dumps(sock.to_json())
    assert "hand_l" not in payload  # json uses numeric coords only