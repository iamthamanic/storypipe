"""Optional CLI bridge to ``podclip`` (Option A: one CLI, two separate repos).

This module is strictly lazy and MUST NEVER be imported by ``storypipe.produce``
or any deterministic rendering stage. ``podclip`` handles non-deterministic
podcast ingest, highlight scoring, and clip export; StoryPipe remains offline
and deterministic.
"""
from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

from .errors import StoryPipeError

INSTALL_HINT = (
    "Install podclip in this environment (pip install -e ../podclip) "
    "or set PODCLIP_BIN=/path/to/podclip"
)


def _podclip_version() -> str | None:
    try:
        return importlib.metadata.version("podclip")
    except importlib.metadata.PackageNotFoundError:
        return None


def find_podclip() -> dict:
    """Discover ``podclip`` via ``PODCLIP_BIN``, in-process import, or ``PATH``."""
    env_bin = os.environ.get("PODCLIP_BIN")
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return {
                "available": True,
                "mode": "binary",
                "version": _podclip_version(),
                "location": str(p),
                "install_hint": INSTALL_HINT,
            }

    spec = importlib.util.find_spec("podclip.cli")
    if spec is not None:
        return {
            "available": True,
            "mode": "python",
            "version": _podclip_version(),
            "location": spec.origin,
            "install_hint": INSTALL_HINT,
        }

    which_bin = shutil.which("podclip")
    if which_bin:
        return {
            "available": True,
            "mode": "binary",
            "version": _podclip_version(),
            "location": which_bin,
            "install_hint": INSTALL_HINT,
        }

    return {
        "available": False,
        "mode": None,
        "version": None,
        "location": None,
        "install_hint": INSTALL_HINT,
    }


def run_podclip(clip_args: Sequence[str]) -> int:
    """Forward ``clip_args`` verbatim to ``podclip`` and return its exit code."""
    info = find_podclip()
    args_list = list(clip_args)
    if not info["available"]:
        raise StoryPipeError(
            "PODCLIP_MISSING",
            f"podclip is not installed or on PATH. {INSTALL_HINT}.",
            stage="clip",
            details=info,
        )

    if info["mode"] == "python":
        mod = importlib.import_module("podclip.cli")
        try:
            rc = mod.main(args_list)
            return int(rc) if rc is not None else 0
        except SystemExit as exc:
            if isinstance(exc.code, int):
                return exc.code
            return 0 if exc.code is None else 1

    proc = subprocess.run([info["location"], *args_list])
    return int(proc.returncode)
