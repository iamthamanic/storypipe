import numpy as np
from PIL import Image
import pytest

from storypipe.cel.plate import settings
from storypipe.filmsets import layers, plan


@pytest.mark.parametrize("bad", [None, {"width": False}, {"strength": 2},
    {"ink": "zzzzzz"}, {"ramp": ["333333"]}, {"noise": 1}, {"width": float("nan")}])
def test_bad_options(bad):
    with pytest.raises(ValueError):
        settings(bad)


def test_deterministic_plate_and_mask():
    rgb = Image.new("RGB", (96, 64), "#d4d4d4")
    depth = np.full((64, 96), 1800, np.uint16)
    depth[:, :48] = 900
    natural, mask = layers(rgb, depth, 2000, "natural")
    first, front = layers(rgb, depth, 2000, "cel")
    second, _ = layers(rgb, depth, 2000, "cel")
    assert front.getchannel("A").tobytes() == mask.getchannel("A").tobytes()
    assert first.tobytes() == second.tobytes() != natural.tobytes()
    assert natural.tobytes() == rgb.tobytes()
    assert np.asarray(first)[:, 46:50].min() < np.asarray(first)[:, :20].min()
    assert len(first.crop((0, 0, 20, 64)).getcolors()) == 1


def test_color_edges_without_depth_break():
    rgb = Image.new("RGB", (96, 64), "#ededed")
    rgb.paste("#555555", (0, 0, 48, 64))
    depth = np.full((64, 96), 1800, np.uint16)
    ink, _ = layers(rgb, depth, 2000, "cel")
    flat, _ = layers(rgb, depth, 2000, "cel", {"strength": 0})
    assert np.asarray(ink)[:, 46:50].mean() < np.asarray(flat)[:, 46:50].mean()


def test_recipe_is_opt_in():
    recipe = dict(schema="storypipe.filmset/1", id="set", resolution=[360,640],
                  shots=[dict(id="pan", eye_mm=[0,0,500], target_mm=[0,0,0])])
    assert plan(recipe) == plan(dict(recipe, look="cel", cel={"width": 1.3}))
    with pytest.raises(ValueError):
        plan(dict(recipe, cel={}))
