from types import SimpleNamespace
import pytest

from storypipe import svgkit as svg
from storypipe.humanrig import adapt_part, assemble, candidate_library, pivots
from storypipe.errors import StoryPipeError


def test_format_and_attributes():
    assert svg.P((-0.001, 3.125), (1.238, 4)) == "0 3.12 1.24 4"
    assert svg.path("M1 2", "none", "#000", 1.25) == (
        '<path d="M1 2" fill="none" stroke="#000" stroke-width="1.25" '
        'stroke-linejoin="round" stroke-linecap="round"/>')
    assert svg.el("path", title='a&"b') == '<path title="a&amp;&quot;b"/>'
    with pytest.raises(ValueError):
        svg.f(float("nan"))


def test_mirror_commands():
    assert svg.mir("M2 4 A2 3 0 0 1 4 5 Z", 7) == "M 12 4 A 2 3 0 0 0 10 5 Z"
    assert svg.mir_items(['<path id="p" d="M1 0"/>'], 3) == ['<path id="p" d="M 5 0"/>']
    with pytest.raises(ValueError):
        svg.mir("m0 1", 0)


def test_shapes():
    assert svg.disc(3, 5, 1, kappa=.5) == svg.rrect(2, 4, 4, 6, 1, kappa=.5)
    assert svg.oval(0, 0, 2, 4, kappa=.5).startswith("M0 -4 C1 -4 2 -2 2 0 ")
    assert svg.catmull_bezier([(0, 0), (6, 0), (6, 6)], False, tension=1) == (
        "M0 0 C1 0 5 -1 6 0 C7 1 6 5 6 6")
    assert svg.unit((0, 0), (3, 4)) == ((.6, .8), 5)
    with pytest.raises(ValueError):
        svg.unit((2, 4), (2, 4))


def test_profile_pivots():
    g = dict(views={"a": dict(r=[10, -2], l=[10, 4], face=[10, 2])},
             pelvis=[10, 10], neck=[10, 4], shoulder_y=5,
             fore_arm=[1, 2], hand=[-1, 3], anchor=[1, 1])
    row = pivots(SimpleNamespace(shoulder_scale=2), g, 1)["a"]
    assert row["face"] == [10, 3] and row["anchor_l"] == [19, 11]
    assert row["hand_r"] == [6, 10]


def test_transformed_part():
    opts = dict(palette={"#aa0000": "#001122"}, widths={"whole": [5], "value": 2},
                source=[2, 3], target=[8, 9], scale=.5, viewbox="0 0 20 20")
    raw = '<svg><path fill="#AA0000" stroke-width="5.0"/></svg>'
    assert adapt_part(raw, **opts) == svg.svgdoc([
        '<g transform="translate(8 9) scale(0.5) translate(-2 -3)"><path fill="#001122" stroke-width="2"/></g>'
    ], opts["viewbox"])
    with pytest.raises(StoryPipeError):
        adapt_part("<svg><script/></svg>", **opts)


def test_assembly():
    parts = dict(head=["H"], neck=["N"])
    assert assemble(parts, ["neck", "head"], -1, "0 0 4 5") == svg.svgdoc([
        '<g id="neck">N</g><g id="head"><g id="head_art" transform="translate(0 -1)">H</g></g>'
    ], "0 0 4 5")
    with pytest.raises(ValueError):
        assemble(parts, ["neck", "neck"], 0, "0 0 4 5")


def test_isolated_writes(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    link = tmp_path / "link"
    link.symlink_to(source)
    with pytest.raises(ValueError):
        candidate_library(source, link / "bad")
    out = tmp_path / "out"
    assert candidate_library(source, out).is_dir()
    with pytest.raises(FileExistsError):
        candidate_library(source, out)


def test_prefixed_artwork_is_not_lost():
    src = '<s:svg xmlns:s="http://www.w3.org/2000/svg"><s:path d="M1 1L2 2"/></s:svg>'
    opts = dict(palette={}, widths={"whole": [], "value": 1}, source=(0, 0), target=(0, 0),
                scale=1, viewbox="0 0 4 4")
    assert '<path d="M1 1L2 2"' in adapt_part(src, **opts)
    with pytest.raises(ValueError):
        adapt_part("<svg></svg>", **opts)
