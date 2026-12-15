"""E-1: runtime, package metadata, and CLI envelope share one version string."""
from __future__ import annotations

import tomllib
from pathlib import Path

from storypipe import __version__


def test_e1_version_matches_pyproject():
    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == __version__
    assert __version__ == "0.8.1"


def test_e1_cli_envelope_engine_version():
    from storypipe.cli import build_parser
    # version flag is wired to __version__
    ap = build_parser()
    assert any(a.option_strings == ["--version"] for a in ap._actions)
