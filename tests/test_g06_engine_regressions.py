"""G06 engine regressions — freeze checksum helper and power-grip optimize ordering."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FREEZE = REPO / "experimental/procedural-hand-three/src/g02cd_freeze.py"
GRIP_FIT = REPO / "src/storypipe/procedural/power_grip_fit.py"


def test_g02cd_freeze_uses_sha256_file_not_undefined_helper() -> None:
    text = FREEZE.read_text(encoding="utf-8")
    assert "_sha256_file" not in text, "g02cd_freeze must not call undefined _sha256_file"
    tree = ast.parse(text)
    imports = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "g02b_retarget_cup"
        for node in node.names
    }
    assert "sha256_file" in imports


def test_g02cd_freeze_sha256_file_roundtrip(tmp_path: Path) -> None:
  import sys

  sys.path.insert(0, str(REPO / "experimental/procedural-hand-three/src"))
  from g02b_retarget_cup import sha256_file  # noqa: WPS433

  p = tmp_path / "x.bin"
  p.write_bytes(b"g06-freeze-sha256-regression")
  h1 = sha256_file(p)
  assert len(h1) == 64 and h1.isalnum()
  p.write_bytes(b"mutated")
  assert sha256_file(p) != h1


def test_power_grip_fit_better_defined_before_first_use() -> None:
    """Regression: coupled Nelder-Mead path must not call _better before its def (086316c1 bug)."""
    text = GRIP_FIT.read_text(encoding="utf-8")
    if "_better(" not in text:
        pytest.skip("simplified fit_power_grip_cylinder has no _better helper")
    first_call = text.index("_better(")
    def_match = re.search(r"\n    def _better\(", text)
    assert def_match is not None, "_better must be defined inside fit_power_grip_cylinder"
    assert def_match.start() < first_call, "_better definition must precede first call"