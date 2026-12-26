"""Opt-in 3D hand-layer validation and moving-pivot layer import."""
from __future__ import annotations

import json
import shutil
from ..errors import StoryPipeError
from ..raster import inspect_png
from ..util import inside
from .core import MOVING_OUT_SCHEMA
from pathlib import Path


def validate_optin_3d_hand_layers(plan: dict, manifest: dict) -> dict:
    """Validate opt-in 3D hand+prop raster layers against G07 safety invariants.

    No-op when neither the plan nor manifest uses ``hand_3d`` opt-in metadata
    (keeps legacy SVG / 2D plans completely untouched).
    """
    props_map = (manifest or {}).get("props") or {}
    opt_in_assets: list[dict] = []

    for b in plan.get("blocks") or []:
        block_props = [p for p in (b.get("props") or []) if isinstance(p, dict) and p.get("id")]
        block_prop_ids = {p["id"] for p in block_props}
        shots = b.get("shots") or []

        # Inspect each prop used in the block
        for p in block_props:
            pid = p["id"]
            pv = p.get("view", "front")
            vspec = ((props_map.get(pid) or {}).get("views") or {}).get(pv) or {}
            h3d = vspec.get("hand_3d")
            if not isinstance(h3d, dict):
                continue

            # 1. Require validated grip provenance
            prov = h3d.get("grip_provenance")
            if not isinstance(prov, dict):
                raise StoryPipeError(
                    "HAND_3D_GRIP_UNVALIDATED",
                    f"prop '{pid}/{pv}' opt-in hand_3d missing grip_provenance",
                    stage="render3d.g07",
                )
            if (
                not prov.get("pose_sha256")
                or not prov.get("prop_sha256")
                or prov.get("side") not in ("left", "right")
                or float(prov.get("diameter_mm") or 0.0) <= 0.0
                or prov.get("contact_ok") is not True
            ):
                raise StoryPipeError(
                    "HAND_3D_GRIP_UNVALIDATED",
                    f"prop '{pid}/{pv}' hand_3d grip_provenance is incomplete or unvalidated",
                    stage="render3d.g07",
                    details={"prop": pid, "view": pv},
                )

            # 2. Reject duplicate 2D+3D prop in the same block / shot
            replaces = h3d.get("replaces_props") or h3d.get("replaces_prop") or []
            if isinstance(replaces, str):
                replaces = [replaces]
            shot_prop_ids: set[str] = set()
            for sh in shots:
                for ev in sh.get("events") or []:
                    if ev.get("channel") in ("prop", "attach", "hold") and ev.get("value"):
                        shot_prop_ids.add(str(ev["value"]))
            for rep in replaces:
                if rep in block_prop_ids or rep in shot_prop_ids:
                    raise StoryPipeError(
                        "HAND_3D_DUPLICATE_PROP",
                        f"opt-in 3D layer '{pid}/{pv}' replaces 2D prop '{rep}', which is still present in block {b.get('id', '?')}",
                        stage="render3d.g07",
                        details={"opt_in": pid, "duplicate_2d_prop": rep},
                    )

            # 3. Reject projection mismatch against shot/block camera projection
            layer_proj = str(h3d.get("projection") or "").strip().lower()
            if layer_proj:
                block_proj = str(b.get("projection") or "").strip().lower()
                if block_proj and block_proj != layer_proj:
                    raise StoryPipeError(
                        "HAND_3D_PROJECTION_MISMATCH",
                        f"prop '{pid}/{pv}' projection '{layer_proj}' != block projection '{block_proj}'",
                        stage="render3d.g07",
                    )
                for sh in shots:
                    sh_proj = str(sh.get("projection") or sh.get("camera_projection") or "").strip().lower()
                    if sh_proj and sh_proj != layer_proj:
                        raise StoryPipeError(
                            "HAND_3D_PROJECTION_MISMATCH",
                            f"prop '{pid}/{pv}' projection '{layer_proj}' != shot '{sh.get('id', '?')}' projection '{sh_proj}'",
                            stage="render3d.g07",
                        )

            opt_in_assets.append({"asset_id": f"prop/{pid}/{pv}", "side": prov["side"], "projection": layer_proj or "orthographic"})

    return {"checked": len(opt_in_assets), "opt_in_assets": opt_in_assets}


def validate_moving_output(out_dir: Path, job: dict, cfg: dict | None = None) -> dict:
    """Validate a moving-anchor spatial 3D output manifest (``storypipe.render3d.moving_output/1.0``).

    Preserves the fixed-pivot guard on static ``import_layer`` while allowing explicitly
    validated per-frame projected anchors, camera parity metadata, and occlusion tags.
    """
    mp = Path(out_dir) / "output.json"
    if not mp.is_file():
        raise StoryPipeError("RENDER3D_NO_OUTPUT", f"renderer wrote no {mp.name}")
    m = json.loads(mp.read_text(encoding="utf-8"))
    if m.get("schema") != MOVING_OUT_SCHEMA or m.get("job_sha256") != job["job_sha256"]:
        raise StoryPipeError("RENDER3D_OUTPUT", "moving output manifest schema / job hash mismatch")
    want = [f["id"] for f in job["frames"]]
    got = [f.get("id") for f in (m.get("frames") or [])]
    if got != want:
        raise StoryPipeError("RENDER3D_OUTPUT", f"moving output frames {got} != job frames {want}")

    frames: list[dict] = []
    for f in m["frames"]:
        info = inspect_png(Path(out_dir), f["path"], need_alpha=True)
        if [info["w"], info["h"]] != job["size"]:
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: {info['w']}x{info['h']} != job size {job['size']}")
        pts = f.get("projected") or {}
        if "wrist" not in pts:
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: moving spatial output requires projected['wrist']")
        for k, v in pts.items():
            if not (isinstance(v, list) and len(v) >= 2 and all(isinstance(float(x), float) for x in v[:2])):
                raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: projected point {k} invalid: {v!r}")
        depth = f.get("depth_m")
        if not isinstance(depth, (int, float)):
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: missing numeric depth_m")
        cam_parity = f.get("camera_parity") or {}
        if not isinstance(cam_parity.get("applied_in_3d"), bool):
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: camera_parity.applied_in_3d boolean required")
        if cam_parity.get("kind") not in ("ortho", "orthographic", "perspective"):
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: invalid camera_parity.kind={cam_parity.get('kind')!r}")
        occ = f.get("occlusion") or {}
        if not isinstance(occ.get("hand_behind_body"), bool):
            raise StoryPipeError("RENDER3D_OUTPUT", f"{f['path']}: occlusion.hand_behind_body boolean required")
        frames.append({
            "id": f["id"],
            **info,
            "projected": pts,
            "depth_m": float(depth),
            "camera_parity": cam_parity,
            "occlusion": occ,
        })

    ren = m.get("renderer") or {}
    if cfg and cfg.get("version") and ren.get("version") != cfg["version"]:
        raise StoryPipeError("RENDER3D_OUTPUT", f"renderer version {ren.get('version')} != pinned {cfg['version']}")
    return {"schema": MOVING_OUT_SCHEMA, "renderer": ren, "job_sha256": job["job_sha256"], "frames": frames}


def import_moving_layer(
    out: dict,
    out_dir: Path,
    library_root: Path,
    rel_dir: str,
    *,
    anchor_key: str = "wrist",
    grips: dict | None = None,
    exposure: int = 1,
    replaces_2d_props: list[str] | None = None,
    active_2d_prop_ids: set[str] | None = None,
    svg_camera_transform: str | None = None,
) -> dict:
    """Import a validated moving-anchor 3D raster sequence without touching ``import_layer``'s fixed-pivot guard."""
    from ..procedural.scene import assert_no_double_camera_transform

    if out.get("schema") != MOVING_OUT_SCHEMA:
        raise StoryPipeError("RENDER3D_OUTPUT", f"expected {MOVING_OUT_SCHEMA}, got {out.get('schema')!r}")

    replaces = list(replaces_2d_props or [])
    active_2d = set(active_2d_prop_ids or ())
    for rep in replaces:
        if rep in active_2d:
            raise StoryPipeError(
                "HAND_3D_DUPLICATE_PROP",
                f"moving 3D layer replaces 2D prop '{rep}', which is still active in scene",
                stage="render3d.moving",
                details={"duplicate_2d_prop": rep},
            )

    camera_applied_in_3d = bool(out["frames"] and out["frames"][0]["camera_parity"].get("applied_in_3d"))
    assert_no_double_camera_transform(
        three_camera_applied=camera_applied_in_3d,
        svg_camera_transform=svg_camera_transform,
    )

    dest = inside(library_root, rel_dir, "raster dir")
    dest.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    frame_anchors: list[list[float]] = []
    frame_grips: list[dict] = []
    frame_depths_m: list[float] = []
    for f in out["frames"]:
        if anchor_key not in f["projected"]:
            raise StoryPipeError("RENDER3D_OUTPUT", f"frame {f['id']}: projected anchor {anchor_key} missing")
        name = f"{f['id']}.png"
        shutil.copyfile(Path(out_dir) / f["path"], dest / name)
        files.append(f"{rel_dir}/{name}")
        frame_anchors.append([round(float(v), 3) for v in f["projected"][anchor_key][:2]])
        frame_depths_m.append(round(float(f["depth_m"]), 6))
        if grips:
            fg_entry = {}
            for g, (point_key, _rules) in grips.items():
                if point_key in f["projected"]:
                    fg_entry[g] = [round(float(v), 3) for v in f["projected"][point_key][:2]]
            frame_grips.append(fg_entry)

    spec: dict = {
        "raster": files,
        "anchor": frame_anchors[0] if frame_anchors else [0.0, 0.0],
        "frame_anchors": frame_anchors,
        "exposure": int(exposure),
        "spatial_layer": {
            "schema": MOVING_OUT_SCHEMA,
            "anchor_key": anchor_key,
            "camera_applied_in_3d": camera_applied_in_3d,
            "replaces_2d_props": replaces,
            "frame_depths_m": frame_depths_m,
        },
        "source": {"job_sha256": out["job_sha256"], "renderer": out["renderer"]},
    }
    if grips:
        spec["frame_grips"] = frame_grips
        p0 = out["frames"][0]["projected"]
        spec["grips"] = {
            g: {**rules, "at": [round(float(v), 3) for v in p0[point][:2]]}
            for g, (point, rules) in grips.items()
            if point in p0
        }
    return spec
