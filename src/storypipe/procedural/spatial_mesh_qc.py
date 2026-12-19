"""Deformed-hand mesh distance QC (table, prop, torso) for G06 gates.

VTK implicit distances on skinned hand vertices — same method as PH-REV review tools.
"""
from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

REPO = Path(__file__).resolve().parents[3]
TORSO_FIXTURE = REPO / ".qa/fixtures/g06/torso_vertices.json"
G02_ASSETS = REPO / "experimental/procedural-hand-three/assets"

TABLE_PENETRATION_TOL_MM = 0.10
PROP_PENETRATION_TOL_MM = 2.0

# Test-only geometry that fakes depth occlusion without VTK torso clearance (GrokBuild §2).
FORBIDDEN_TEST_ONLY_GEOMETRY_KEYS = frozenset({"behind_body_right_flank_occluder"})


def vtk_available() -> bool:
    try:
        import vtkmodules.vtkFiltersCore  # noqa: F401

        return True
    except ImportError:
        return False


def _glb_arrays(path: Path):
    data = path.read_bytes()
    end = 20 + struct.unpack_from("<I", data, 12)[0]
    meta = json.loads(data[20:end])
    buf = data[end + 8 :]

    def array(i: int) -> np.ndarray:
        desc = meta["accessors"][i]
        view = meta["bufferViews"][desc["bufferView"]]
        n = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}[desc["type"]]
        dtype = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[desc["componentType"]]
        offset = view.get("byteOffset", 0) + desc.get("byteOffset", 0)
        return np.ndarray((desc["count"], n), dtype=dtype, buffer=buf, offset=offset).copy()

    return meta, array


def _vtk_distance_fn(vertices: np.ndarray, indices: np.ndarray):
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkFiltersCore import vtkImplicitPolyDataDistance

    points = vtkPoints()
    points.SetData(numpy_to_vtk(vertices.astype(np.float64), deep=True))
    triangles = vtkCellArray()
    triangles.SetData(3, numpy_to_vtkIdTypeArray(indices.ravel().astype(np.int64), deep=True))
    mesh = vtkPolyData()
    mesh.SetPoints(points)
    mesh.SetPolys(triangles)
    distance = vtkImplicitPolyDataDistance()
    distance.SetInput(mesh)

    def eval_mm(pts: np.ndarray) -> np.ndarray:
        return np.array([distance.EvaluateFunction(p) for p in pts], dtype=float) * 1000.0

    return eval_mm


def _matrix4(values: list) -> np.ndarray:
    return np.array(values, dtype=float).reshape(4, 4).T


def _bone_matrix(bone: dict, node: dict) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = Rotation.from_quat(bone["quaternion"]).as_matrix() * np.array(node.get("scale", [1, 1, 1]))
    m[:3, 3] = bone["position"]
    return m


class SkinnedHandMesh:
    """LBS hand mesh (matches ``recheck.py`` Hand.pose)."""

    def __init__(self, glb_path: Path):
        meta, array = _glb_arrays(glb_path)
        skin = meta["skins"][0]
        self.nodes = [meta["nodes"][i] for i in skin["joints"]]
        self.names = [n["name"] for n in self.nodes]
        self.wrist = self.names.index("wrist")
        self.bind = array(6).reshape(-1, 4, 4).transpose(0, 2, 1)
        self.joints = array(3)
        self.weights = array(4).astype(float)
        self.weights /= self.weights.sum(axis=1, keepdims=True)
        self.vertices = np.c_[array(0), np.ones(len(self.weights))]
        dom = self.joints[np.arange(len(self.weights)), self.weights.argmax(1)]
        self.bone_labels = np.array(self.names)[dom]

    def pose(self, frame: dict) -> tuple[np.ndarray, np.ndarray]:
        bones = {b["name"]: b for b in frame["bones"]}
        transforms = np.array([_bone_matrix(bones[n["name"]], n) for n in self.nodes])
        skin = (transforms @ self.bind)[self.joints]
        vertices = np.einsum("ij,ijkl,il->ik", self.weights, skin, self.vertices)
        world = _matrix4(frame["hand_world"]) @ self.bind[self.wrist].astype(float)
        bottle = _matrix4(frame["prop_world"])
        xyz = (vertices @ world.T)[:, :3]
        local = (vertices @ (np.linalg.inv(bottle) @ world).T)[:, :3]
        return xyz, local


def _torso_distance_fn(torso_path: Path):
    torso = np.array(json.loads(torso_path.read_text()), dtype=float).reshape(-1, 3)
    uniq, inv = np.unique(torso, axis=0, return_inverse=True)
    return _vtk_distance_fn(uniq, inv.reshape(-1, 3))


@dataclass
class FrameMeshMetrics:
    frame: int
    phase: str
    linked: bool
    hand_to_prop_mm: float
    hand_to_table_mm: float | None
    prop_to_table_mm: float
    hand_vertices_in_torso: int
    hand_to_torso_mm: float | None
    min_prop_bone: str
    min_table_bone: str | None


class SpatialMeshQC:
    def __init__(self, *, hand_glb: Path, prop_glb: Path, torso_vertices: Path | None = None):
        if not vtk_available():
            raise RuntimeError("vtk required for spatial_mesh_qc")
        meta, array = _glb_arrays(prop_glb)
        prop_verts = array(0).astype(float)
        self._prop_dist = _vtk_distance_fn(prop_verts, array(4).reshape(-1, 3))
        self._prop_bind = prop_verts
        self.hand = SkinnedHandMesh(hand_glb)
        torso_path = torso_vertices or TORSO_FIXTURE
        self._torso_dist = _torso_distance_fn(torso_path) if torso_path.is_file() else None

    def measure_frame(self, frame: dict, job: dict, *, occlusion: bool = False, g04_isolated: bool = False) -> FrameMeshMetrics:
        xyz, local = self.hand.pose(frame)
        table_y = float(job.get("scene", {}).get("table_y", -0.06))
        if g04_isolated:
            mask = np.linalg.norm(xyz[:, [0, 2]], axis=1) < 0.1795
        else:
            mask = (np.abs(xyz[:, 0]) < 0.36) & (np.abs(xyz[:, 2] - 0.12) < 0.18)

        prop_mm = self._prop_dist(local)
        prop_transform = _matrix4(frame["prop_world"])
        prop_world = self._prop_bind @ prop_transform[:3, :3].T + prop_transform[:3, 3]
        prop_table = (float(prop_world[:, 1].min()) - table_y) * 1000.0

        table_mm = np.full(len(xyz), np.inf)
        table_mm[mask] = (xyz[mask, 1] - table_y) * 1000.0
        hand_table = float(table_mm.min()) if mask.any() else None

        torso_n = 0
        torso_min = None
        if occlusion and self._torso_dist is not None:
            body_mm = self._torso_dist(xyz)
            torso_n = int((body_mm < 0).sum())
            torso_min = float(body_mm.min())

        return FrameMeshMetrics(
            frame=int(frame["i"]),
            phase=str(frame.get("phase", "")),
            linked=bool(frame.get("linked")),
            hand_to_prop_mm=float(prop_mm.min()),
            hand_to_table_mm=hand_table,
            prop_to_table_mm=float(prop_table),
            hand_vertices_in_torso=torso_n,
            hand_to_torso_mm=torso_min,
            min_prop_bone=str(self.hand.bone_labels[prop_mm.argmin()]),
            min_table_bone=str(self.hand.bone_labels[table_mm.argmin()]) if mask.any() else None,
        )


def scan_job(
    job: dict,
    *,
    bundle_dir: Path,
    side: str = "right",
    occlusion: bool = False,
    g04_isolated: bool = False,
) -> list[FrameMeshMetrics]:
    hand = G02_ASSETS / f"webxr-{side}.glb"
    prop = bundle_dir / "props/medicine_bottle_cup_retarget.glb"
    qc = SpatialMeshQC(hand_glb=hand, prop_glb=prop)
    return [qc.measure_frame(f, job, occlusion=occlusion, g04_isolated=g04_isolated) for f in job["frames"]]


def mesh_qc_bundle_dir() -> Path:
    """Resolve grip-first bundle; STORYPIPE_GRIP_BUNDLE override else private store."""
    env_bundle = os.environ.get("STORYPIPE_GRIP_BUNDLE")
    if env_bundle:
        return Path(env_bundle).expanduser()
    env_home = os.environ.get("HOME")
    if env_home is not None and env_home == "":
        return Path("/nonexistent/empty-home-refuse-fallback")
    home = Path(env_home) if env_home else Path.home()
    return home / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work"


def preflight_mesh_qc_environment() -> list[str]:
    """Fail-closed blockers for mandatory G06 mesh QC (empty HOME must not skip→0)."""
    errs: list[str] = []
    home = os.environ.get("HOME")
    if home is not None and home == "":
        errs.append("empty HOME — refuse private evidence fallback (BLOCKED)")
    bundle = mesh_qc_bundle_dir()
    if not (bundle / "summary.json").is_file():
        errs.append(f"grip-first bundle missing: {bundle}")
    if not vtk_available():
        errs.append("vtk not importable — mandatory mesh QC BLOCKED")
    return errs


def find_forbidden_test_geometry(job: dict, *, app_js_text: str | None = None) -> list[str]:
    """Keys/mesh hooks that exist only to cheat occlusion gates."""
    found: list[str] = []
    scene = job.get("scene") or {}
    char = scene.get("character")
    if isinstance(char, dict):
        for key in FORBIDDEN_TEST_ONLY_GEOMETRY_KEYS:
            if key in char:
                found.append(f"job.scene.character.{key}")
    notes = job.get("notes") or {}
    if notes.get("test_only_flank_occluder"):
        found.append("job.notes.test_only_flank_occluder")
    if app_js_text:
        for key in FORBIDDEN_TEST_ONLY_GEOMETRY_KEYS:
            if key in app_js_text:
                found.append(f"app.js references {key}")
    return found


def violations(metrics: list[FrameMeshMetrics], *, occlusion: bool = False) -> list[str]:
    errs: list[str] = []
    for m in metrics:
        key = f"f{m.frame:03d} {m.phase}"
        if m.hand_to_prop_mm < -PROP_PENETRATION_TOL_MM:
            errs.append(f"{key} hand/prop {m.hand_to_prop_mm:.3f} mm")
        if m.hand_to_table_mm is not None and m.hand_to_table_mm < -TABLE_PENETRATION_TOL_MM:
            errs.append(f"{key} hand/table {m.hand_to_table_mm:.3f} mm (bone {m.min_table_bone})")
        if m.prop_to_table_mm < -TABLE_PENETRATION_TOL_MM:
            errs.append(f"{key} prop/table {m.prop_to_table_mm:.3f} mm")
        if occlusion and m.hand_vertices_in_torso > 0:
            errs.append(f"{key} hand/torso {m.hand_vertices_in_torso} verts, {m.hand_to_torso_mm:.3f} mm")
    return errs


def count_grip_regions_within_2mm(bundle_dir: Path, side: str, frame: dict) -> int:
    """15-region cup grip audit (G02v2) from frozen measure JSON + live mesh."""
    from .grip_contact_metrics import REGION_BONES_15

    path = bundle_dir / "grip" / f"grip_measure_{side}_Cup.json"
    if not path.is_file():
        raise FileNotFoundError(f"missing grip region spec {path}")
    spec = json.loads(path.read_text(encoding="utf-8"))
    regions = spec["contact_metrics_15region"]["regions_15"]
    meta, array = _glb_arrays(bundle_dir / "props/medicine_bottle_cup_retarget.glb")
    prop_dist = _vtk_distance_fn(array(0).astype(float), array(4).reshape(-1, 3))
    hand = SkinnedHandMesh(G02_ASSETS / f"webxr-{side}.glb")
    _, local = hand.pose(frame)
    dist_mm = prop_dist(local)
    hits = 0
    for bone in REGION_BONES_15:
        mask = hand.bone_labels == bone
        if not mask.any():
            continue
        if float(np.abs(dist_mm[mask]).min()) <= 2.0:
            hits += 1
    return hits