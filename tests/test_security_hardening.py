"""Security hardening regressions (defusedxml SVG parsing + subprocess timeout)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from storypipe import filmsets, rig2import, svgsafe
from storypipe.errors import StoryPipeError

XXE_SVG = (
    '<?xml version="1.0"?>'
    '<!DOCTYPE svg [<!ENTITY xxe "boom">]>'
    '<svg xmlns="http://www.w3.org/2000/svg"><text>&xxe;</text></svg>'
)


@pytest.mark.parametrize(
    "bad_svg",
    [
        XXE_SVG,
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)"/></svg>',
    ],
)
def test_svgsafe_rejects_unsafe_svg(bad_svg: str):
    with pytest.raises(StoryPipeError) as exc:
        svgsafe.sanitize_text(bad_svg, "evil.svg")
    assert exc.value.code == "UNSAFE_SVG"


def test_rig2import_rejects_xxe_via_defusedxml(tmp_path: Path):
    evil = tmp_path / "evil.svg"
    evil.write_text(XXE_SVG, encoding="utf-8")
    assert rig2import._svg_nonempty(evil) is False
    with pytest.raises(StoryPipeError) as exc:
        rig2import._inner_markup(evil)
    assert exc.value.code == "UNSAFE_SVG"


def test_rig2import_accepts_valid_svg(tmp_path: Path):
    good = tmp_path / "good.svg"
    good.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><path id="p1" d="M0 0 L10 10"/></svg>',
        encoding="utf-8",
    )
    assert rig2import._svg_nonempty(good) is True
    assert "arm__p1" in rig2import._inner_markup(good, id_prefix="arm")


def test_filmsets_build_passes_timeout(tmp_path: Path):
    recipe = tmp_path / "recipe.json"
    recipe.write_text('{"id": "test_set", "room": {"source": "test"}, "resolution": [4, 4]}', encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    captured: dict = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        (out / "observations.json").write_text('{"frames": []}', encoding="utf-8")

    with (
        patch.object(filmsets, "plan", return_value=[]),
        patch.object(filmsets, "stage", return_value={}),
        patch.object(filmsets.subprocess, "run", side_effect=fake_run),
    ):
        filmsets.build(recipe, out)

    assert captured["argv"][0] == "blender"
    assert captured["kwargs"].get("timeout") == 900
    assert captured["kwargs"].get("check") is True
