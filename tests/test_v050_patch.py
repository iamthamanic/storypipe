"""StoryPipe 0.5.0: manifest-patch can re-point a view's eye and default-mouth art (shared face libraries)."""
from __future__ import annotations

import json

import pytest

from conftest import SVG, w


def test_patch_eyes_and_mouths_of_a_view(project):
    from storypipe.errors import StoryPipeError
    from storypipe.library import Library
    lib = Library(project / "library")
    rel = "rigs/shared/eyes_glare.svg"
    w(project / "library" / rel, SVG.format(vb="0 0 300 460", body='<ellipse cx="120" cy="100" rx="14" ry="6" fill="#fff"/>'))
    eyes = dict(lib.manifest["rigs"]["bob"]["angles"]["front"]["eyes"])
    eyes["glare"] = rel
    lib.patch_manifest(["rigs", "bob", "angles", "front", "eyes"], eyes, note="shared eyes")
    assert json.loads((project / "library/manifest.json").read_text())["rigs"]["bob"]["angles"]["front"]["eyes"]["glare"] == rel
    eyes["missing"] = "rigs/shared/nope.svg"
    with pytest.raises(StoryPipeError):
        lib.patch_manifest(["rigs", "bob", "angles", "front", "eyes"], eyes)
    with pytest.raises(StoryPipeError):
        lib.patch_manifest(["rigs", "bob", "angles", "front", "base"], "x.svg")
