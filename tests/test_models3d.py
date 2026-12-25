import json
import struct
import pytest

from storypipe.errors import StoryPipeError
from storypipe.models3d import layout, validate


def glb(tmp_path, **override):
    doc = dict(asset={"version":"2.0"}, buffers=[{"byteLength":4}],
               bufferViews=[{"buffer":0, "byteLength":4}],
               meshes=[{"primitives":[{"attributes":{"POSITION":0}}]}])
    doc.update(override)
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw)%4)
    path = tmp_path/"fixture.glb"
    path.write_bytes(struct.pack("<4sIII4s",b"glTF",2,32+len(raw),len(raw),b"JSON")
                     + raw + struct.pack("<I4sI",4,b"BIN\0",0))
    return path


@pytest.mark.parametrize("bad", [
    {"animations":[{}]}, {"skins":[{}]}, {"meshes":[]},
    {"images":[{"uri":"file:///missing.png"}]},
    {"buffers":[{"byteLength":4,"uri":"https://example.invalid/b"}]},
    {"buffers":[{"byteLength":99}]},
    {"bufferViews":[{"buffer":0,"byteLength":10}]},
    {"extensionsRequired":["KHR_draco_mesh_compression"]},
    {"images":[{"mimeType":"image/png","bufferView":0}]},
])
def test_bad_import(tmp_path, bad):
    with pytest.raises((ValueError, StoryPipeError, OSError)):
        validate(glb(tmp_path, **bad))


def test_truncated(tmp_path):
    p = glb(tmp_path)
    p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(ValueError):
        validate(p)


def example():
    return (dict(mm=[2000,2500,1000],grid=100,openings=[["door",0,0,500,2000],
                ["window",500,600,500,900]],
                models=[dict(id=n,asset="a",prefer_mm=[500,0]) for n in ("one","two")]),
            {"a":dict(bounds_mm=[500,900,500],surface_mm=[0,450,0],revision="rev")})


def test_real_bounds_and_seat_height():
    spec, rows = example()
    scene = layout(spec,rows)
    assert scene == layout(spec,rows)
    first,second = scene["instances"].values()
    assert first["floor_mm"] == [750,0,350]
    assert first["surface_mm"] == [750,450,350]
    assert second["collision_mm"][0][0] >= 1000
    assert scene["boxes_mm"] == layout({**spec,"models":spec["models"][:1]},rows)["boxes_mm"]


@pytest.mark.parametrize("field,value", [("grid",0),("mm",[800,2000,500]),("mm",[2000,800,1000])])
def test_no_fit(field,value):
    spec,rows = example()
    spec[field] = value
    with pytest.raises(ValueError):
        layout(spec,rows)
