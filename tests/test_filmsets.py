from types import SimpleNamespace
import xml.etree.ElementTree as ET

from PIL import Image
import pytest

from storypipe.filmsets import layers, plan, stage, integrate
from storypipe.compose import compose_svg
from storypipe.errors import StoryPipeError
from storypipe.library import Library
from storypipe.raster import index_meta
from storypipe.util import save_json, sha_file


def recipe():
    return dict(schema="storypipe.filmset/1", id="set", resolution=[360,640],
                shots=[dict(id="pan",eye_mm=[0,0,500],target_mm=[0,0,0],
                            end_eye_mm=[100,0,500],frames=3)])


def test_track_positions():
    frames = plan(recipe())
    assert [f["eye_mm"][0] for f in frames] == [0,50,100]
    assert len(set(f["key"] for f in frames)) == 3


@pytest.mark.parametrize("bad",[dict(frames=1),dict(frames=0),dict(frames=True),
    dict(lens_mm=0),dict(eye_mm=[0,0,0]),dict(eye_mm=[1,2,float('nan')]),
    dict(plane_mm=-1),dict(eye_mm=[-100,0,-500])])
def test_bad_camera(bad):
    config = recipe()
    config["shots"][0].update(bad)
    with pytest.raises(ValueError):
        plan(config)


def test_duplicate():
    config = recipe()
    config["shots"] *= 2
    with pytest.raises(ValueError):
        plan(config)


def test_mask():
    rgb = Image.new("RGB",(3,1),"orange")
    depth = Image.new("I",(3,1))
    depth.putdata([655,1311,65535])
    for style in ["natural","toon"]:
        _, front = layers(rgb,depth,2000,style)
        assert list(front.getchannel("A").tobytes()) == [255,0,0]
    with pytest.raises(ValueError):
        layers(rgb,Image.new("I",(3,1),65535),2000,"toon")


def test_outside(tmp_path):
    cfg = recipe()
    cfg["room"] = dict(id="room",version="v1",source="test",license="test",
                       height_mm=2000,file="../x.glb")
    with pytest.raises(StoryPipeError):
        stage(cfg,tmp_path,tmp_path)


def test_local_layers(tmp_path):
    for i in range(2):
        Image.new("RGBA",(64,64),("red","green")[i]).save(tmp_path/f"{i}.png")
    spec = dict(raster=["0.png","1.png"],shot_local=True,loop=False)
    with pytest.raises(StoryPipeError):
        index_meta(tmp_path,spec,"prop")
    save_json(tmp_path/"manifest.json",dict(schema_version="1.0",backgrounds={
        "room":dict(views={"move":dict(back=spec,foreground=spec)})}))
    library = Library(tmp_path)
    def render(t):
        svg = compose_svg(dict(background=dict(id="room",view="move"),actors=[],props=[],effects=[]),
            dict(actors=[],frame=100,shot_frame=t),dict(tx=0,ty=0,zoom=1),
            SimpleNamespace(fmt=dict(width=64,height=64),data=dict(director={})),library)
        return [v.get("href") for v in ET.fromstring(svg).iter() if v.tag.endswith("image")]
    assert len(render(0)) == 2 and render(0)[0] == render(0)[1]
    assert render(0) != render(1) == render(99)


def test_corrupt_bundle(tmp_path):
    f = tmp_path/"image.png"
    f.write_bytes(b"first")
    save_json(tmp_path/"set.json",dict(schema="storypipe.filmset.result/1",status="draft",
                                        files={f.name:sha_file(f)}))
    f.write_bytes(b"changed")
    with pytest.raises(ValueError,match="changed render"):
        integrate(tmp_path,tmp_path,tmp_path/"out")
