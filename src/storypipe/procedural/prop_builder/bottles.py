"""Watertight medicine bottle and reagent flask builders."""
from __future__ import annotations

import math
from .glb import _build_lathe_geometry, _sha256_file, _write_single_mesh_glb, check_mesh_topology
from pathlib import Path
from storypipe.procedural.katulu_proportion import BOTTLE_BODY_HEIGHT_PER_DIAMETER, CAP_DIAMETER_PER_DIAMETER, CAP_HEIGHT_PER_DIAMETER
from typing import Any


def build_watertight_medicine_bottle(
    path: Path,
    *,
    body_d_mm: float,
    measure: dict | None = None,
    segs: int = 48,
    body_y_range: tuple[float, float] | None = None,
    cap_diameter_per_d: float | None = None,
    cap_height_per_d: float | None = None,
) -> dict[str, Any]:
    """Build watertight Katulu medicine bottle GLB with conical shoulder, neck, cap, and label/cross colors."""
    d_m = float(body_d_mm) / 1000.0
    body_r = 0.5 * d_m
    if body_y_range is not None:
        y_bot, y_top_body = float(body_y_range[0]), float(body_y_range[1])
        body_h = y_top_body - y_bot
    else:
        body_h = BOTTLE_BODY_HEIGHT_PER_DIAMETER * d_m
        y_bot = -0.5 * body_h
        y_top_body = 0.5 * body_h
    shoulder_h = 0.20 * d_m
    neck_r = 0.50 * body_r
    neck_h = 0.13 * d_m
    # Issue #7: cap is 0.83 D across and 0.38 D tall. cap_r uses body radius,
    # so 0.83 * body_r is a cap diameter of 0.83 D.
    cap_d_ratio = CAP_DIAMETER_PER_DIAMETER if cap_diameter_per_d is None else float(cap_diameter_per_d)
    cap_h_ratio = CAP_HEIGHT_PER_DIAMETER if cap_height_per_d is None else float(cap_height_per_d)
    cap_r = cap_d_ratio * body_r
    cap_h = cap_h_ratio * d_m

    y_sh1 = y_top_body + shoulder_h
    y_neck1 = y_sh1 + neck_h
    y_cap1 = y_neck1 + cap_h

    amber = "#c98e4d"
    cap_col = "#ede5d7"
    label_col = "#f3eddf"
    cross_col = "#ab4545"

    # Keep ring offsets >= 0.3 mm so 1 um vertex weld never collapses adjacent rings.
    rings: list[tuple[float, float, str]] = [
        (body_r * 0.90, y_bot, amber),
        (body_r, y_bot + 0.002, amber),
        (body_r, y_bot + 0.25 * body_h, amber),
        (body_r, y_bot + 0.32 * body_h, label_col),
        (body_r, y_bot + 0.50 * body_h, label_col),
        (body_r, y_bot + 0.68 * body_h, label_col),
        (body_r, y_bot + 0.76 * body_h, amber),
        (body_r, y_top_body, amber),
        # Conical shoulder (genuine frustum taper + subtle fillet)
        (0.82 * body_r + 0.18 * neck_r, y_top_body + 0.28 * shoulder_h, amber),
        (0.45 * body_r + 0.55 * neck_r, y_top_body + 0.72 * shoulder_h, amber),
        (neck_r, y_sh1, amber),
        (neck_r, y_neck1, amber),
        # Cap lip & screw cap
        (cap_r, y_neck1 + 0.001, cap_col),
        (cap_r, y_cap1 - 0.002, cap_col),
        (cap_r * 0.92, y_cap1, cap_col),
    ]

    def color_fn(x: float, y: float, z: float, ang: float, base_hex: str) -> str:
        # Paint front (+Z) label and red cross onto body vertex colors as fallback.
        if base_hex == label_col and z > 0.25 * body_r:
            rel_y = (y - y_bot) / body_h
            az = abs(math.atan2(x, z))
            if (az < 0.14 and 0.38 <= rel_y <= 0.62) or (az < 0.34 and 0.46 <= rel_y <= 0.54):
                return cross_col
            return label_col
        if base_hex == label_col:
            return amber
        return base_hex

    pos_f, nrm_f, uv_f, col_f, idx_u = _build_lathe_geometry(rings, segs=segs, color_fn=color_fn)
    topo = check_mesh_topology(pos_f.astype(float), idx_u.reshape(-1, 3).astype(int))
    if not topo["watertight"]:
        raise RuntimeError(f"medicine bottle not watertight: {topo}")

    _write_single_mesh_glb(
        path,
        name="medicine_bottle_cup_retarget",
        pos_f=pos_f,
        nrm_f=nrm_f,
        uv_f=uv_f,
        col_f=col_f,
        idx_u=idx_u,
    )

    total_h = y_cap1 - y_bot
    spec: dict[str, Any] = {
        "schema": "g02b.prop_manifest/2",
        "status": "KANDIDAT",
        "asset_id": "medicine_bottle_cup_retarget",
        "file": path.name,
        "sha256": _sha256_file(path),
        "units": "m",
        "body_diameter_mm": round(float(body_d_mm), 2),
        "body_radius_m": round(body_r, 6),
        "body_straight_height_m": round(body_h, 6),
        "shoulder_height_m": round(shoulder_h, 6),
        "neck_diameter_mm": round(2.0 * neck_r * 1000.0, 2),
        "neck_height_m": round(neck_h, 6),
        "cap_diameter_mm": round(2.0 * cap_r * 1000.0, 2),
        "cap_height_m": round(cap_h, 6),
        "total_height_m": round(total_h, 6),
        "total_height_mm": round(total_h * 1000.0, 2),
        "local_y_min_m": round(y_bot, 6),
        "local_y_max_m": round(y_cap1, 6),
        "topology": topo,
        "grip_zone": {
            "shape": "cylinder",
            "diameter_mm": round(float(body_d_mm), 2),
            "height_mm": round(body_h * 1000.0, 2),
            "y_range_m": [round(y_bot, 6), round(y_top_body, 6)],
            "axis": "Y",
            "note": "Grip zone matches measured target Cup inscribed cylinder; zero geometry change for G03.",
        },
        "silhouette": "cylinder body, conical shoulder, narrow neck, screw cap — medicine bottle",
        "historical_46mm_fixture": "unchanged; this is a separate grip-first asset id",
    }
    if measure:
        spec["derived_from_measure"] = {
            "right_d_mm": (measure.get("right") or {}).get("inscribed_diameter_mm"),
            "left_d_mm": (measure.get("left") or {}).get("inscribed_diameter_mm"),
            "chosen_d_mm": round(float(body_d_mm), 2),
            "choice_rule": "mean(L,R) inscribed diameter at thr=270; bottle adapts to grip",
        }
    return spec


def build_watertight_reagent_flask(
    path: Path,
    *,
    grip_d_mm: float,
    grip_height_mm: float | None = None,
    segs: int = 48,
    body_y_range: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Build 2nd reuse prop (flared-base lab reagent flask) with IDENTICAL grip zone."""
    d_m = float(grip_d_mm) / 1000.0
    grip_r = 0.5 * d_m
    if body_y_range is not None:
        y_g0, y_g1 = float(body_y_range[0]), float(body_y_range[1])
        grip_h = y_g1 - y_g0
    else:
        grip_h = (float(grip_height_mm) / 1000.0) if grip_height_mm else (1.422 * d_m)
        y_g0 = -0.5 * grip_h
        y_g1 = 0.5 * grip_h
    base_r = 1.32 * grip_r
    base_h = 0.22 * d_m
    rim_r = 1.22 * grip_r
    collar_h = 0.30 * d_m

    y_bot = y_g0 - base_h
    y_top = y_g1 + collar_h

    glass = "#6d8b99"
    rim = "#d8e4ea"
    band = "#f3eddf"

    rings: list[tuple[float, float, str]] = [
        (base_r * 0.94, y_bot, glass),
        (base_r, y_bot + 0.004, glass),
        (base_r * 0.96, y_bot + 0.35 * base_h, glass),
        (grip_r, y_g0, glass),
        (grip_r, y_g0 + 0.35 * grip_h, band),
        (grip_r, y_g0 + 0.65 * grip_h, band),
        (grip_r, y_g1, glass),
        (rim_r * 0.92, y_g1 + 0.45 * collar_h, rim),
        (rim_r, y_top - 0.004, rim),
        (rim_r * 0.88, y_top, rim),
    ]

    pos_f, nrm_f, uv_f, col_f, idx_u = _build_lathe_geometry(rings, segs=segs)
    topo = check_mesh_topology(pos_f.astype(float), idx_u.reshape(-1, 3).astype(int))
    if not topo["watertight"]:
        raise RuntimeError(f"reagent flask not watertight: {topo}")

    _write_single_mesh_glb(
        path,
        name="lab_reagent_cup_retarget",
        pos_f=pos_f,
        nrm_f=nrm_f,
        uv_f=uv_f,
        col_f=col_f,
        idx_u=idx_u,
    )

    total_h = y_top - y_bot
    return {
        "schema": "g02b.prop_manifest/2",
        "status": "KANDIDAT",
        "asset_id": "lab_reagent_cup_retarget",
        "file": path.name,
        "sha256": _sha256_file(path),
        "units": "m",
        "body_diameter_mm": round(float(grip_d_mm), 2),
        "body_radius_m": round(grip_r, 6),
        "body_straight_height_m": round(grip_h, 6),
        "total_height_m": round(total_h, 6),
        "total_height_mm": round(total_h * 1000.0, 2),
        "local_y_min_m": round(y_bot, 6),
        "local_y_max_m": round(y_top, 6),
        "topology": topo,
        "grip_zone": {
            "shape": "cylinder",
            "diameter_mm": round(float(grip_d_mm), 2),
            "height_mm": round(grip_h * 1000.0, 2),
            "y_range_m": [round(y_g0, 6), round(y_g1, 6)],
            "axis": "Y",
            "note": "Reuse proof prop: flared base + rim collar outside identical cylindrical grip zone.",
        },
        "silhouette": "flared reagent base, cylindrical grip waist, pouring collar rim",
    }
