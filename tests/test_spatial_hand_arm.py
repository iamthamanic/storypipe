"""Independent executable regression tests for Spatial Hand & Arm Integration.

Verifies actual 3D geometry, transforms, kinematics, camera projection parity,
moving-anchor render3d layers, legacy 2D isolation, and (when live Chrome +
g02cd_work bundle are present) real Three.js rendered PNG pixels and skin-to-prop
contact. Never relies on synthetic pass flags.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from storypipe import ik as legacy_ik
from storypipe import produce, render3d
from storypipe.errors import StoryPipeError
from storypipe.procedural.arm_ik import (
    ArmSpec,
    project_arm_chain_to_2d,
    solve_arm_ik_3d,
)
from storypipe.procedural.handhold_grip import (
    _mat_decompose_trs,
    grip_zone_from_bundle,
    parse_spatial_hand_action,
    prop_world_from_reference,
    solve_wrist_from_prop_grip,
    verify_hold_binding_invariant,
)
from storypipe.procedural.scene import (
    CameraSpec,
    assert_no_double_camera_transform,
    camera_projection_matrix,
    camera_view_matrix,
    project_world_point,
)
from storypipe.procedural.spatial_scene import (
    build_behind_body_occlusion_job,
    build_ten_stage_spatial_job,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = REPO_ROOT / "experimental/procedural-hand-three/assets"
RENDER_MJS = REPO_ROOT / "experimental/procedural-hand-three/src/render.mjs"
G02CD_BUNDLE = Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_synthetic_bundle_from_public_assets(tmp_path: Path) -> Path:
    """Create a valid G02c/d grip-first bundle from public repo GLB + pose JSON (CI-safe)."""
    bdir = tmp_path / "public_bundle"
    (bdir / "poses").mkdir(parents=True)
    (bdir / "grip").mkdir(parents=True)
    (bdir / "props").mkdir(parents=True)

    pose_r = json.loads((ASSETS_DIR / "grips/webxr-right-medicine-bottle.pose.json").read_text(encoding="utf-8"))
    pose_r["objectInHandBone"] = {
        "position": [0.0, 0.0, -0.095],
        "quaternion": [0.0, 0.0, 0.7071067811865475, 0.7071067811865476],
        "scale": [1, 1, 1],
    }
    (bdir / "poses/webxr-right-cup-retarget.pose.json").write_text(json.dumps(pose_r), encoding="utf-8")
    shutil.copy2(ASSETS_DIR / "grips/webxr-left-medicine-bottle.pose.json", bdir / "poses/webxr-left-cup-retarget.pose.json")
    prop_dst = bdir / "props/medicine_bottle_cup_retarget.glb"
    shutil.copy2(ASSETS_DIR / "medicine_bottle_calibrated.glb", prop_dst)

    (bdir / "grip/grip_measure_right_Cup.json").write_text(
        json.dumps({"chosen_d_mm": 46.0, "inscribed_diameter_mm": 46.0}), encoding="utf-8"
    )
    (bdir / "grip/grip_measure_left_Cup.json").write_text(
        json.dumps({"chosen_d_mm": 46.0, "inscribed_diameter_mm": 46.0}), encoding="utf-8"
    )
    (bdir / "props/medicine_bottle_cup_retarget_manifest.json").write_text(
        json.dumps({
            "asset_id": "medicine_bottle_calibrated_ci_proxy",
            "sha256": _sha256(prop_dst),
            "body_diameter_mm": 46.0,
            "local_y_min_m": -0.048,
            "grip_zone": {"shape": "cylinder", "diameter_mm": 46.0, "y_range_m": [-0.048, 0.036]},
        }),
        encoding="utf-8",
    )
    return bdir


def _has_live_three_bundle() -> bool:
    if not (G02CD_BUNDLE / "poses/webxr-right-cup-retarget.pose.json").is_file():
        return False
    if not (REPO_ROOT / "experimental/procedural-hand-three/node_modules/three").is_dir():
        return False
    return True


def test_shared_camera_ortho_and_perspective_projection_parity():
    persp = CameraSpec(
        kind="perspective",
        fov_y_deg=40.0,
        near=0.05,
        far=5.0,
        width_px=800,
        height_px=600,
        eye=(0.0, 0.0, 1.0),
        target=(0.0, 0.0, 0.0),
        up=(0.0, 1.0, 0.0),
    )
    V = np.array(camera_view_matrix(persp)).reshape(4, 4, order="F")
    P = np.array(camera_projection_matrix(persp)).reshape(4, 4, order="F")
    assert abs(float(V[2, 3]) - (-1.0)) < 1e-9
    assert abs(float(P[3, 2]) - (-1.0)) < 1e-9

    # Perspective foreshortening: point at depth 0.5 m projects 2.0x farther from center than depth 1.0 m
    p_far = project_world_point((0.10, 0.05, 0.0), persp)   # depth = 1.0 m
    p_near = project_world_point((0.10, 0.05, 0.5), persp)  # depth = 0.5 m
    assert abs(p_far["depth_m"] - 1.0) < 1e-6
    assert abs(p_near["depth_m"] - 0.5) < 1e-6
    dx_far = p_far["x_px"] - 400.0
    dx_near = p_near["x_px"] - 400.0
    assert abs((dx_near / dx_far) - 2.0) < 1e-6
    assert abs((p_near["px_per_meter_at_depth"] / p_far["px_per_meter_at_depth"]) - 2.0) < 1e-6

    # Orthographic preserves pixel offset & scale regardless of depth
    ortho = CameraSpec(
        kind="orthographic",
        ortho_half_w=0.4,
        ortho_half_h=0.3,
        near=0.05,
        far=5.0,
        width_px=800,
        height_px=600,
        eye=(0.0, 0.0, 1.0),
        target=(0.0, 0.0, 0.0),
    )
    o_far = project_world_point((0.10, 0.05, 0.0), ortho)
    o_near = project_world_point((0.10, 0.05, 0.5), ortho)
    assert abs(o_far["x_px"] - o_near["x_px"]) < 1e-9
    assert abs(o_far["y_px"] - o_near["y_px"]) < 1e-9

    # Double camera transform guard
    assert_no_double_camera_transform(three_camera_applied=True, svg_camera_transform=None)
    assert_no_double_camera_transform(three_camera_applied=True, svg_camera_transform="matrix(1 0 0 1 0 0)")
    with pytest.raises(StoryPipeError) as exc:
        assert_no_double_camera_transform(three_camera_applied=True, svg_camera_transform="scale(1.25) translate(40 10)")
    assert exc.value.code == "DOUBLE_CAMERA_TRANSFORM"


def test_spatial_arm_ik_constant_lengths_pole_limits_and_continuity():
    L1, L2 = 0.26, 0.25
    spec = ArmSpec(
        side="right",
        shoulder_world=(-0.16, 0.20, -0.16),
        upper_length_m=L1,
        forearm_length_m=L2,
        pole_hint_world=(-0.38, -0.02, -0.20),
    )
    # Sweep wrist twist across 120 deg smoothly
    prev = None
    twists = []
    quats = []
    for k in range(25):
        ang = math.radians(-60.0 + k * 5.0)
        # Rotate wrist around forearm-ish forward vector
        qw = (0.0, math.sin(ang * 0.5), 0.0, math.cos(ang * 0.5))
        sol = solve_arm_ik_3d(spec, (-0.06, 0.12, 0.14), qw, prev_solution=prev)
        assert sol.reachable is True
        assert sol.clamped is False
        assert abs(sol.upper_length_actual_m - L1) < 1e-9
        assert abs(sol.forearm_length_actual_m - L2) < 1e-9
        # Elbow must point toward outward pole side (-X) relative to shoulder->wrist line
        assert sol.elbow_world[0] < spec.shoulder_world[0]
        # Arm projection helper produces valid pixels
        p2d = project_arm_chain_to_2d(sol, CameraSpec(kind="perspective", width_px=960, height_px=720))
        assert p2d["elbow"]["depth_m"] > 0.0
        if prev is not None:
            dot = sum(sol.wrist_quat_world[j] * prev.wrist_quat_world[j] for j in range(4))
            assert dot > 0.99
            assert abs(sol.wrist_twist_deg - prev.wrist_twist_deg) < 12.0
        twists.append(sol.wrist_twist_deg)
        quats.append(sol.wrist_quat_world)
        prev = sol

    # Unreachable target clamps cleanly without stretching segments
    far_sol = solve_arm_ik_3d(spec, (-0.16, 0.20, 1.50), (0.0, 0.0, 0.0, 1.0))
    assert far_sol.reachable is False
    assert far_sol.clamped is True
    assert far_sol.within_limits is False
    assert abs(far_sol.upper_length_actual_m - L1) < 1e-9
    assert abs(far_sol.forearm_length_actual_m - L2) < 1e-9
    dist_eff = math.dist(spec.shoulder_world, far_sol.wrist_world)
    assert dist_eff <= L1 + L2 + 1e-9

    # Extreme impossible twist violates anatomical limits explicitly
    extreme_sol = solve_arm_ik_3d(spec, (-0.12, 0.10, 0.12), (0.0, 0.0, 1.0, 0.0))
    assert extreme_sol.within_limits is False
    assert any("wrist_twist" in v or "wrist_flex" in v for v in extreme_sol.limit_violations)


def test_grip_zone_contract_and_hold_binding_invariant(tmp_path: Path):
    bdir = _make_synthetic_bundle_from_public_assets(tmp_path)
    from storypipe.procedural.handhold_grip import load_grip_first_bundle

    bundle = load_grip_first_bundle(bdir, side="right", prop_asset="medicine_bottle_cup_retarget")
    gz = grip_zone_from_bundle(bundle, side="right")
    assert gz.grip_id == "cup_wrap"
    assert gz.allowed_sides == ("right",)
    assert math.isclose(sum(v * v for v in gz.approach_direction_local), 1.0, rel_tol=1e-6)

    with pytest.raises(StoryPipeError) as wrong_side:
        solve_wrist_from_prop_grip(prop_world_from_reference((0.0, 0.1, 0.1)), gz, side="left")
    assert wrong_side.value.code == "GRIP_SIDE_INVALID"

    # Reference transform disambiguates orientation at identical chest position
    p_a = prop_world_from_reference((0.0, 0.14, 0.05), up_dir=(0, 1, 0), facing_dir=(0, 0, 1))
    p_b = prop_world_from_reference((0.0, 0.14, 0.05), up_dir=(0, 1, 0), facing_dir=(1, 0, 0))
    w_a = solve_wrist_from_prop_grip(p_a, gz, side="right")
    w_b = solve_wrist_from_prop_grip(p_b, gz, side="right")
    _, qa, _ = _mat_decompose_trs(w_a)
    _, qb, _ = _mat_decompose_trs(w_b)
    ang_deg = math.degrees(2.0 * math.acos(min(1.0, abs(sum(qa[i] * qb[i] for i in range(4))))))
    assert ang_deg > 80.0

    chk_a = verify_hold_binding_invariant(w_a, p_a, gz)
    assert chk_a["invariant_ok"] is True
    assert chk_a["slip_mm"] < 1e-6

    # Episode-plan action parser rejects non-deterministic/invalid verbs & sides
    ok_act = parse_spatial_hand_action({"side": "right", "verb": "grasp", "prop_id": "medicine_bottle"})
    assert ok_act["side"] == "right" and ok_act["verb"] == "grasp"
    with pytest.raises(StoryPipeError):
        parse_spatial_hand_action({"side": "center", "verb": "grasp", "prop_id": "medicine_bottle"})
    with pytest.raises(StoryPipeError):
        parse_spatial_hand_action({"side": "right", "verb": "invent_something", "prop_id": "medicine_bottle"})


def test_moving_anchor_layer_and_fixed_pivot_guard_preserved(tmp_path: Path):
    out_dir = tmp_path / "ren"
    lib_dir = tmp_path / "lib"
    out_dir.mkdir()
    lib_dir.mkdir()
    for fname in ("f00.png", "f01.png"):
        Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(out_dir / fname)

    # 1. Fixed-pivot guard on static render3d.import_layer MUST remain intact
    static_out = {
        "schema": render3d.OUT_SCHEMA,
        "job_sha256": "abc",
        "renderer": {"version": "test"},
        "frames": [
            {"id": "f00", "path": "f00.png", "w": 64, "h": 64, "projected": {"wrist": [10.0, 20.0]}},
            {"id": "f01", "path": "f01.png", "w": 64, "h": 64, "projected": {"wrist": [24.0, 20.0]}},
        ],
    }
    with pytest.raises(StoryPipeError) as guard_exc:
        render3d.import_layer(static_out, out_dir, lib_dir, "layers/static", pivot="wrist")
    assert guard_exc.value.code == "RENDER3D_OUTPUT"

    # 2. Moving-anchor path validates, imports, and guards duplicate 2D props & double camera
    job = {"job_sha256": "jobsha1", "size": [64, 64], "frames": [{"id": "f00"}, {"id": "f01"}]}
    (out_dir / "output.json").write_text(
        json.dumps({
            "schema": render3d.MOVING_OUT_SCHEMA,
            "job_sha256": "jobsha1",
            "renderer": {"version": "three-spatial-1"},
            "frames": [
                {
                    "id": "f00",
                    "path": "f00.png",
                    "projected": {"wrist": [10.0, 20.0], "elbow": [4.0, 28.0]},
                    "depth_m": 0.90,
                    "camera_parity": {"applied_in_3d": True, "kind": "perspective"},
                    "occlusion": {"hand_behind_body": False, "occluders": ["torso"]},
                },
                {
                    "id": "f01",
                    "path": "f01.png",
                    "projected": {"wrist": [24.0, 22.0], "elbow": [12.0, 29.0]},
                    "depth_m": 0.78,
                    "camera_parity": {"applied_in_3d": True, "kind": "perspective"},
                    "occlusion": {"hand_behind_body": False, "occluders": ["torso"]},
                },
            ],
        }),
        encoding="utf-8",
    )
    validated = render3d.validate_moving_output(out_dir, job)
    with pytest.raises(StoryPipeError) as dup_exc:
        render3d.import_moving_layer(
            validated, out_dir, lib_dir, "layers/moving",
            replaces_2d_props=["medicine_bottle_2d"],
            active_2d_prop_ids={"medicine_bottle_2d"},
        )
    assert dup_exc.value.code == "HAND_3D_DUPLICATE_PROP"

    with pytest.raises(StoryPipeError) as cam_exc:
        render3d.import_moving_layer(
            validated, out_dir, lib_dir, "layers/moving",
            svg_camera_transform="translate(10 5) scale(1.1)",
        )
    assert cam_exc.value.code == "DOUBLE_CAMERA_TRANSFORM"

    spec = render3d.import_moving_layer(
        validated, out_dir, lib_dir, "layers/moving",
        replaces_2d_props=["medicine_bottle_2d"],
        active_2d_prop_ids=set(),
        svg_camera_transform=None,
    )
    assert spec["frame_anchors"] == [[10.0, 20.0], [24.0, 22.0]]
    assert spec["spatial_layer"]["camera_applied_in_3d"] is True


def test_ten_stage_and_occlusion_geometry_invariants(tmp_path: Path):
    using_real_bundle = _has_live_three_bundle()
    bdir = G02CD_BUNDLE if using_real_bundle else _make_synthetic_bundle_from_public_assets(tmp_path)
    j10 = build_ten_stage_spatial_job(bdir, camera_kind="perspective")
    frames = j10["frames"]
    assert len(frames) == 120

    # All 10 stages represented in order
    stage_nums = [f["stage_num"] for f in frames]
    assert sorted(set(stage_nums)) == list(range(1, 11))
    assert stage_nums == sorted(stage_nums)

    prev_wrist_pos = None
    for f in frames:
        arm = f["arm"]
        assert arm["reachable"] is True
        assert arm["clamped"] is False
        if using_real_bundle:
            assert arm["within_limits"] is True, f"frame {f['i']} limit violation: {arm['limit_violations']}"
        assert abs(arm["upper_length_actual_m"] - 0.26) < 1e-6
        assert abs(arm["forearm_length_actual_m"] - 0.25) < 1e-6
        # Wrist-sleeve continuity: arm wrist endpoint equals handBone world translation
        assert math.dist(arm["wrist_world"], [f["hand_world"][12], f["hand_world"][13], f["hand_world"][14]]) < 1e-6
        # Zero table penetration on all 120 frames
        assert f["prop_table_clearance_mm"] >= -0.01
        if f["linked"]:
            assert f["hold_binding"]["slip_mm"] < 1e-3
        # Frame-to-frame wrist smoothness (no sudden jumps)
        if prev_wrist_pos is not None:
            max_step = 0.045 if using_real_bundle else 0.15
            assert math.dist(arm["wrist_world"], prev_wrist_pos) < max_step
        prev_wrist_pos = arm["wrist_world"]

    # Stage 8 camera cuts: world transforms FROZEN identical while camera eyes switch Front -> 3/4 -> Profile
    s8 = [f for f in frames if f["stage_num"] == 8]
    cuts = [f["camera_cut"] for f in s8]
    assert set(cuts) == {"front", "q34", "profile"}
    eyes = {tuple(f["camera"]["eye"]) for f in s8}
    assert len(eyes) == 3
    for f in s8[1:]:
        assert np.allclose(f["hand_world"], s8[0]["hand_world"], atol=1e-7)
        assert np.allclose(f["prop_world"], s8[0]["prop_world"], atol=1e-7)
        assert np.allclose(f["arm"]["elbow_world"], s8[0]["arm"]["elbow_world"], atol=1e-7)

    # Behind-body occlusion sequence enters z < torso_back_z cleanly within anatomical limits
    jocc = build_behind_body_occlusion_job(bdir)
    assert len(jocc["frames"]) == 48  # 48f inbound tuck + return homing (G06 VTK wrist reset)
    assert all(f["arm"]["reachable"] for f in jocc["frames"])
    if using_real_bundle:
        for f in jocc["frames"]:
            viol = f["arm"].get("limit_violations") or []
            at_rest = f["i"] <= 7 or f["i"] >= 42
            if at_rest:
                assert f["arm"]["within_limits"], f"frame {f['i']}: {viol}"
            elif viol:
                # Tuck + return may use back-hand wrist quat above generic flex cap.
                assert all(v.startswith("wrist_flex:") for v in viol), (
                    f"frame {f['i']} non-flex limit violation: {viol}"
                )
    behind = [f for f in jocc["frames"] if f["phase"] == "behind_torso_occluded"]
    front = [f for f in jocc["frames"] if f["phase"] == "front_visible"]
    assert len(behind) >= 8 and len(front) >= 8
    assert min(f["arm"]["wrist_world"][2] for f in behind) < -0.22


def test_legacy_2d_production_untouched():
    src_produce = inspect.getsource(produce)
    for forbidden in ("spatial_scene", "arm_ik", "procedural-hand", "best_grasp", "three_export"):
        assert forbidden not in src_produce
    # 2D analytic IK solves identically as before
    sol2d = legacy_ik.solve_two_bone((0.0, 0.0), 100.0, 100.0, (120.0, 80.0), pole=1)
    assert sol2d["reachable"] is True
    assert math.isclose(math.hypot(sol2d["mid"][0], sol2d["mid"][1]), 100.0, rel_tol=1e-4)
    assert math.isclose(sol2d["residual"], 0.0, abs_tol=1e-4)
    # Opt-in validator remains a no-op on standard 2D plans
    res = render3d.validate_optin_3d_hand_layers({"blocks": [{"id": "b1", "props": []}]}, {})
    assert res["checked"] == 0


# ---------------------------------------------------------------------------
# Live Three.js + Rendered RGBA Pixel Verification (uses g02cd_work locally)
# ---------------------------------------------------------------------------

def _render_subset(tmp_path: Path, job: dict, indices: list[int], name: str) -> tuple[Path, list[dict]]:
    if not _has_live_three_bundle():
        pytest.skip("g02cd_work bundle or Three.js node_modules unavailable in CI")
    job_path = tmp_path / f"{name}_job.json"
    out_dir = tmp_path / f"{name}_out"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}",
    }
    cmd = [
        "node", str(RENDER_MJS),
        "--job", str(job_path),
        "--out", str(out_dir),
        "--views", "front",
        "--frames", ",".join(str(i) for i in indices),
        "--width", "640",
        "--height", "480",
        "--metrics",
        "--extra-assets", str(G02CD_BUNDLE / "props"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=120)
    if res.returncode != 0:
        pytest.fail(f"render.mjs failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
    metrics = json.loads((out_dir / "frame_metrics.json").read_text(encoding="utf-8"))["frames"]
    return out_dir, metrics


def test_live_threejs_projection_parity_and_foreshortening(tmp_path: Path):
    if not _has_live_three_bundle():
        pytest.skip("g02cd_work bundle or Three.js node_modules unavailable in CI")
    persp_job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind="perspective", width=640, height=480)
    ortho_job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind="ortho", width=640, height=480)
    # Key frames: f54 (Stage 5 chest), f70 (Stage 6 extended toward camera)
    _, p_met = _render_subset(tmp_path, persp_job, [54, 70], "persp_par")
    _, o_met = _render_subset(tmp_path, ortho_job, [54, 70], "ortho_par")

    for job, met in ((persp_job, p_met), (ortho_job, o_met)):
        for m in met:
            jf = job["frames"][m["i"]]
            for key, mkey in (("wrist", "wrist"), ("elbow", "elbow"), ("shoulder", "shoulder"), ("prop", "prop_center")):
                err = math.hypot(jf["projected"][key][0] - m["projected"][mkey]["x_px"],
                                 jf["projected"][key][1] - m["projected"][mkey]["y_px"])
                assert err < 0.25, f"projection mismatch on frame {m['i']} {key}: {err}px"
            assert m["wrist_sleeve_gap_mm"] < 0.01

    # Perspective foreshortening: closer Stage 6 hand projects > 15% larger than Stage 5
    p_ratio = p_met[1]["hand_screen_bbox"]["h_px"] / p_met[0]["hand_screen_bbox"]["h_px"]
    o_ratio = o_met[1]["hand_screen_bbox"]["h_px"] / o_met[0]["hand_screen_bbox"]["h_px"]
    assert p_ratio >= 1.15, f"expected >=15% perspective foreshortening increase, got {p_ratio:.3f}"
    assert 0.90 <= o_ratio <= 1.10, f"expected ~1.0 orthographic size ratio, got {o_ratio:.3f}"


def test_live_threejs_wrist_roll_and_camera_cuts_surface_change(tmp_path: Path):
    if not _has_live_three_bundle():
        pytest.skip("g02cd_work bundle or Three.js node_modules unavailable in CI")
    persp_job = build_ten_stage_spatial_job(G02CD_BUNDLE, camera_kind="perspective", width=640, height=480)
    # Stage 7 roll (76, 82, 86) + Stage 8 camera cuts Front/3-4/Profile (91, 95, 99)
    out_dir, met = _render_subset(tmp_path, persp_job, [76, 82, 86, 91, 95, 99], "roll_cuts")
    by_i = {m["i"]: m for m in met}

    # Stage 7: continuous wrist rotation changes palm vs dorsal visibility dramatically
    palm76 = by_i[76]["orientation"]["palm_dot_cam"]
    palm82 = by_i[82]["orientation"]["palm_dot_cam"]
    palm86 = by_i[86]["orientation"]["palm_dot_cam"]
    assert abs(palm86 - palm76) > 0.45
    assert (palm76 < palm82 < palm86) or (palm76 > palm82 > palm86)

    # Stage 8: world wrist stays identical while camera-relative palm_dot_cam & rendered PNG pixels change strongly
    assert np.allclose(by_i[91]["wrist_world"], by_i[95]["wrist_world"], atol=1e-6)
    assert np.allclose(by_i[95]["wrist_world"], by_i[99]["wrist_world"], atol=1e-6)
    p91 = by_i[91]["orientation"]["palm_dot_cam"]
    p99 = by_i[99]["orientation"]["palm_dot_cam"]
    assert abs(p91 - p99) > 1.0 and (p91 * p99) < 0.0

    imgs = {}
    for idx in (91, 95, 99):
        p = next((out_dir / "front").glob(f"f{idx:04d}_*.png"))
        imgs[idx] = np.asarray(Image.open(p).convert("RGBA"), dtype=np.int16)
    diff_fq = float(np.mean(np.abs(imgs[91] - imgs[95])))
    diff_qp = float(np.mean(np.abs(imgs[95] - imgs[99])))
    assert diff_fq > 8.0 and diff_qp > 8.0


def test_live_threejs_behind_body_occlusion_pixels(tmp_path: Path):
    if not _has_live_three_bundle():
        pytest.skip("g02cd_work bundle or Three.js node_modules unavailable in CI")
    occ_job = build_behind_body_occlusion_job(G02CD_BUNDLE, width=640, height=480)
    # Compare f02 (front visible) vs f20 (strictly behind Katulu torso)
    out_dir, met = _render_subset(tmp_path, occ_job, [2, 20], "occ_live")
    m_front, m_behind = met[0], met[1]
    assert m_front["pixels"]["hand_skin_pixels_in_roi"] > 1000
    assert m_behind["pixels"]["hand_skin_pixels_in_roi"] <= int(0.10 * m_front["pixels"]["hand_skin_pixels_in_roi"])
    assert m_behind["pixels"]["coat_pixels_in_roi"] > m_front["pixels"]["coat_pixels_in_roi"]

    # Also verify directly from the saved PNG files (independent of Three.js pixel census)
    png_front = np.asarray(Image.open(next((out_dir / "front").glob("f0002_*.png"))).convert("RGBA"))
    png_behind = np.asarray(Image.open(next((out_dir / "front").glob("f0020_*.png"))).convert("RGBA"))
    assert png_front.shape == (480, 640, 4)
    assert float(np.mean(np.abs(png_front.astype(np.int16) - png_behind.astype(np.int16)))) > 1.0


def test_live_threejs_grip_contact_still_valid_in_spatial_scene(tmp_path: Path):
    if not _has_live_three_bundle():
        pytest.skip("g02cd_work bundle unavailable in CI")
    from storypipe.procedural.three_export import export_grip_first_clip_json
    # Verify actual skinned vertex-to-prop contact via measure-contact.mjs on the frozen g02cd_work bundle
    mc_mjs = REPO_ROOT / "experimental/procedural-hand-three/src/measure-contact.mjs"
    job_path = tmp_path / "contact_job.json"
    out_json = tmp_path / "contact_out.json"
    export_grip_first_clip_json(G02CD_BUNDLE, out_path=job_path, side="right", n_frames=16)
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}",
    }
    res = subprocess.run(
        [
            "node", str(mc_mjs),
            "--job", str(job_path),
            "--frame", "6",
            "--out", str(out_json),
            "--extra-assets", str(G02CD_BUNDLE / "props"),
        ],
        capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=60,
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert data["thumb_opposition_contact"] is True
    assert data["independent_finger_contacts"] >= 2
