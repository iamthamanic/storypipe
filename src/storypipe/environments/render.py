"""Three.js headless hybrid environment frame render."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ..errors import StoryPipeError
from ..util import atomic_write, dump_json, sha_file, utc_now
from .camera_presets import LIGHTING, PRESETS
from .store import EnvironmentStore
from .soft_raster import render_template_soft
from .style import get_style


def _engine_root() -> Path:
    return Path(__file__).resolve().parents[3] / "engines" / "environment-three"


def _node_script() -> Path:
    p = _engine_root() / "render-frame.mjs"
    if not p.is_file():
        raise StoryPipeError("ENV_RENDER", f"Three.js renderer missing: {p}")
    return p


def _resolve_objects(store: EnvironmentStore, tpl: dict) -> list[dict]:
    out = []
    for obj in tpl.get("objects") or []:
        aid = obj.get("asset_id")
        try:
            asset = store.get_doc("assets", aid)
        except StoryPipeError:
            continue
        bundle_rel = asset.get("bundle_dir")
        blob = asset.get("blob_path")
        if not bundle_rel or not blob:
            continue
        bundle_abs = store.project.root / bundle_rel
        row = dict(obj)
        row["bundle_dir"] = str(bundle_abs)
        row["blob_path"] = blob
        out.append(row)
    return out


def render_frame(
    store: EnvironmentStore,
    tpl: dict,
    *,
    camera: str = "wide",
    lighting: str = "afternoon",
    out: Path,
    width: int | None = None,
    height: int | None = None,
) -> dict:
    cam = PRESETS.get(camera) or PRESETS["wide"]
    lit = LIGHTING.get(lighting) or LIGHTING["afternoon"]
    style = get_style(tpl.get("style_id", "katulu_toon"))
    job = {
        "width": width or store.project.fmt["width"],
        "height": height or store.project.fmt["height"],
        "project_root": str(store.project.root),
        "camera": cam,
        "lighting": lit,
        "shell": tpl.get("shell"),
        "objects": _resolve_objects(store, tpl),
        "style": {"toon": {"enabled": True, "ref": style.get("id", "katulu_toon")}},
        "output": str(out.resolve()),
        "clear_color": 0x8eb4d4,
    }
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    eng = _engine_root()
    node_modules = eng / "node_modules"
    if not node_modules.is_dir():
        raise StoryPipeError("ENV_RENDER", f"Run npm ci in {eng}")
    job_path = store.cache_root / "jobs" / f"frame_{out.stem}.json"
    job_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(job_path, dump_json(job))
    env = os.environ.copy()
    env["NODE_PATH"] = str(node_modules)
    node_err: str | None = None
    try:
        proc = subprocess.run(
            ["node", str(_node_script()), "--job", str(job_path)],
            cwd=str(eng),
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        if proc.returncode != 0:
            node_err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        elif not out.is_file() or out.stat().st_size < 2000:
            node_err = f"output too small or missing: {out}"
    except Exception as e:
        node_err = str(e)

    if node_err:
        soft_job = {
            **job,
            "objects": tpl.get("objects") or (tpl.get("body") or {}).get("objects") or job.get("objects"),
            "shell": tpl.get("shell") or (tpl.get("body") or {}).get("shell") or job.get("shell"),
            "camera": {"yaw_deg": 25, "pitch_deg": -12, **(cam if isinstance(cam, dict) else {})},
        }
        soft = render_template_soft(soft_job, out, width=job["width"], height=job["height"])
        return {
            **soft,
            "camera": camera,
            "lighting": lighting,
            "template_id": tpl.get("template_id") or tpl.get("id"),
            "node_fallback_reason": node_err[:500],
        }
    line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "{}"
    try:
        meta = json.loads(line)
    except json.JSONDecodeError:
        meta = {}
    return {
        "output": str(out),
        "sha256": sha_file(out),
        "bytes": out.stat().st_size,
        "camera": camera,
        "lighting": lighting,
        "template_id": tpl.get("id"),
        "technical_status": "TECHNICAL PASS",
        "review_status": "NOT_REVIEWED",
        "utc": utc_now(),
        **meta,
    }
