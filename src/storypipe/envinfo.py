"""Environment + code identity for reproducibility: engine identity, installed-package integrity (dist-info RECORD
hashes -> detects engine code edited after install), dependency freeze + hash, tool versions, series-project git state."""
from __future__ import annotations

import base64
import hashlib
import os
import platform
import shutil
import sys
from importlib import metadata
from pathlib import Path

from . import proc
from .buildinfo import engine_identity
from .util import sha_bytes, sha_file


def code_integrity() -> dict:
    """Verify every installed storypipe file against the wheel RECORD. Editable/source checkouts report git state."""
    try:
        dist = metadata.distribution("storypipe")
    except metadata.PackageNotFoundError:
        return {"mode": "unknown"}
    files = dist.files or []
    rec = [f for f in files if f.hash and str(f).startswith("storypipe/")]
    pkg_dir = Path(__file__).resolve().parent
    if not rec or not Path(dist.locate_file(rec[0])).resolve().is_relative_to(pkg_dir.parent):
        eng = engine_identity()
        return {"mode": "source-checkout", "git_commit": eng["git_commit"], "git_dirty": eng["git_dirty"],
                "tree_sha256": tree_hash(pkg_dir), "modified": [] if not eng["git_dirty"] else ["<git dirty>"]}
    modified, missing = [], []
    h_all = hashlib.sha256()
    for f in sorted(rec, key=str):
        p = Path(dist.locate_file(f))
        if not p.is_file():
            missing.append(str(f))
            continue
        d = base64.urlsafe_b64encode(hashlib.new(f.hash.mode, p.read_bytes()).digest()).rstrip(b"=").decode()
        if d != f.hash.value:
            modified.append(str(f))
        h_all.update(f"{f}:{d}\n".encode())
    return {"mode": "installed-wheel", "files_checked": len(rec), "modified": modified, "missing": missing,
            "tree_sha256": h_all.hexdigest(), "clean": not modified and not missing}


def tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(d.rglob("*.py")):
        h.update(f"{p.relative_to(d)}:{sha_file(p)}\n".encode())
    return h.hexdigest()


def freeze() -> list[str]:
    return sorted({f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata["Name"]}, key=str.lower)


def _first_line(argv):
    exe = shutil.which(argv[0]) if not os.path.isabs(argv[0]) else argv[0]
    if not exe or not Path(exe).is_file():
        return None
    try:
        p = proc.run([exe] + argv[1:], capture_output=True, text=True, timeout=20)
        return ((p.stdout or p.stderr).strip().splitlines() or [""])[0][:200]
    except Exception as e:  # noqa: BLE001
        return f"error: {e}"


def project_git(root: Path) -> dict:
    if not shutil.which("git") or not (Path(root) / ".git").exists():
        return {"git": False}
    c = proc.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
    s = proc.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=30)
    d = proc.run(["git", "-C", str(root), "diff", "HEAD"], capture_output=True, timeout=60)
    changed = [l[3:] for l in s.stdout.splitlines()]
    return {"git": True, "commit": c.stdout.strip() or None, "dirty": bool(changed), "changed_files": changed[:200],
            "diff_sha256": sha_bytes(d.stdout) if d.stdout else None}


def collect(project) -> dict:
    fr = freeze()
    eng = engine_identity()
    bi = {}
    try:
        from . import _build_info as b
        bi = {k: getattr(b, k) for k in dir(b) if k.isupper()}
    except ImportError:
        pass
    return {"schema_version": "1.0", "kind": "storypipe.environment", "engine": eng, "build_info": bi,
            "code_integrity": code_integrity(), "python": sys.version.split()[0], "implementation": platform.python_implementation(),
            "platform": platform.platform(), "machine": platform.machine(), "cpu_count": os.cpu_count(),
            "dependencies": fr, "dependencies_sha256": sha_bytes("\n".join(fr).encode()),
            "tools": {"ffmpeg": _first_line(["ffmpeg", "-version"]),
                      "rhubarb": _first_line([project.tool("rhubarb"), "--version"]) if project.tool("rhubarb") else None},
            "project": {"name": project.data["name"], "root": str(project.root), **project_git(project.root)},
            "env_var_names": sorted(k for k in os.environ if k.startswith(("STORYPIPE", "HF_", "OMP_", "CUDA"))),
            "note": "Only environment variable NAMES are recorded, never values."}
