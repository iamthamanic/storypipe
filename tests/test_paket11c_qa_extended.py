"""Paket 11C extended QA — gates, negative controls, check_video_ff9 wiring."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from storypipe.hand_socket import hand_socket_from_joint_solve
from storypipe.modular_arm_metrics import (
    WRIST_OFFSET_NEGATIVE_MIN_PX,
    evaluate_geometry_gate,
    evaluate_wrist_offset_negative,
    measure_arm_chain,
)
from storypipe.paket11c_rig import katulu_modular_11c_from_rig2
from storypipe.rigmotion import pose_spec

SERIES = Path(os.environ.get("KATULU_SERIES", Path.home() / "storypipe-private/katulu-series-rig2"))
MANIFEST = SERIES / "library/manifest.json"
SP_RUN = Path(os.environ.get("SP_RUN", Path.home() / "Downloads/storypipe/SP_RUN"))
FAIL_MP4 = Path(
    os.environ.get(
        "PAKET11C_FAIL_MP4",
        Path.home() / "Downloads/storypipe/SP_V3/SP_V3/PRIVATE_LOCAL_ONLY/11C_FAIL/KATULU_MODULAR_ARM_PROOF_001.mp4",
    )
)
PASS_MP4 = Path(
    os.environ.get(
        "PAKET11C_PASS_MP4",
        Path.home()
        / "Downloads/storypipe/paket11c_modular_rig_16_12_2026_20:03/07_ANIMATION/KATULU_MODULAR_ARM_PROOF_001.mp4",
    )
)


@pytest.fixture(scope="module")
def rig11c():
    if not MANIFEST.is_file():
        pytest.skip(f"katulu series library missing: {MANIFEST}")
    m = json.loads(MANIFEST.read_text())
    base = m["rigs"].get("katulu_rig2")
    if not base:
        pytest.skip("katulu_rig2 not in manifest")
    return katulu_modular_11c_from_rig2(base)


def _ik_target_from_pose(rig, pose_name: str):
    spec = pose_spec(rig, pose_name, "front")
    ik = (spec.get("ik") or {}).get("left_arm") or {}
    tgt = ik.get("target")
    return spec, tuple(tgt) if tgt else None


def test_geometry_gate_chest_pose(rig11c):
    spec, tgt = _ik_target_from_pose(rig11c, "paket11c_05_chest")
    assert tgt, spec
    m = measure_arm_chain(
        rig11c,
        "front",
        spec,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=tgt,
    )
    gate = evaluate_geometry_gate(m)
    assert gate["ok"], gate


def test_geometry_gate_rest_pose_fk(rig11c):
    spec = pose_spec(rig11c, "paket11c_01_rest", "front")
    m = measure_arm_chain(
        rig11c, "front", spec, shoulder="upper_arm_l", elbow="fore_arm_l", wrist="hand_l"
    )
    gate = evaluate_geometry_gate(m)
    assert gate["ok"], gate


def test_negative_wrist_offset_20px_gate(rig11c):
    target = [158.0, 238.0]
    spec_ok = {"ik": {"left_arm": {"target": target, "blend": 1.0}}, "joints": {"hand_l": 0}}
    m_wrong = measure_arm_chain(
        rig11c,
        "front",
        spec_ok,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=(target[0] + 20.0, target[1]),
    )
    neg = evaluate_wrist_offset_negative(m_wrong, min_residual_px=WRIST_OFFSET_NEGATIVE_MIN_PX)
    assert neg["ok"], neg
    m_ok = measure_arm_chain(
        rig11c,
        "front",
        spec_ok,
        shoulder="upper_arm_l",
        elbow="fore_arm_l",
        wrist="hand_l",
        target_xy=tuple(target),
    )
    assert evaluate_geometry_gate(m_ok)["ok"], m_ok


def test_hand_socket_records_wrist_world(rig11c):
    spec = {"joints": {"upper_arm_l": -60, "fore_arm_l": 40, "hand_l": 0}}
    m = measure_arm_chain(
        rig11c, "front", spec, shoulder="upper_arm_l", elbow="fore_arm_l", wrist="hand_l"
    )
    assert m["elbow"] and m["wrist"]
    sock = hand_socket_from_joint_solve(
        side="left",
        elbow_xy=tuple(m["elbow"]),
        wrist_local=tuple(m["wrist"]),
        wrist_world=tuple(m["wrist"]),
        hand_matrix_rot_deg=0.0,
    )
    assert sock.wrist_xy == sock.world_xy
    j = sock.to_json()
    assert j["side"] == "left" and len(j["world_xy"]) == 2


def test_all_paket11c_pose_names_resolve(rig11c):
    for name in (
        "paket11c_01_rest",
        "paket11c_02_hang",
        "paket11c_03_tpose",
        "paket11c_04_raise",
        "paket11c_05_chest",
        "paket11c_06_return",
    ):
        spec = pose_spec(rig11c, name, "front")
        assert "joints" in spec or "ik" in spec, name


def _run_check_video_ff9(mp4: Path) -> dict:
    script = SP_RUN / "check_video_ff9.py"
    if not script.is_file():
        pytest.skip(f"SP_RUN harness missing: {script}")
    if not mp4.is_file():
        pytest.skip(f"fixture mp4 missing: {mp4}")
    proc = subprocess.run(
        [sys.executable, str(script), str(mp4)],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        pytest.fail(f"check_video_ff9 invalid json: {proc.stdout!r} stderr={proc.stderr!r} exc={exc}")
    data["_exit_code"] = proc.returncode
    return data


@pytest.mark.parametrize("expected,path_env", [("SCREEN_PASS", "PASS"), ("FAIL", "FAIL")])
def test_check_video_ff9_known_clips(expected, path_env):
    mp4 = PASS_MP4 if path_env == "PASS" else FAIL_MP4
    data = _run_check_video_ff9(mp4)
    assert data.get("result") == expected, data
    assert data["_exit_code"] == (0 if expected == "SCREEN_PASS" else 1), data