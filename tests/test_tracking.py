import numpy as np
from PIL import Image, ImageDraw
import pytest

from storypipe.cel.tracking import Camera, stabilize, registered, cast_mask
from storypipe.cel.plate import settings, shade


def view(x=0):
    return Camera(dict(eye_mm=[x,1500,3000], target_mm=[x,1500,0],lens_mm=36), (240,160))


def test_projection_and_reprojection():
    cam = view()
    assert cam.project([0,1500,0]) == (120,80,3000)
    z = np.full((160,240),3000,np.float32)
    image = Image.new("RGB",cam.size,"black")
    image.putpixel((112,80),(255,255,255))
    rgb,ok = registered(cam,z,view(100),z,image)
    assert ok[80,120] and rgb[80,120,0] == pytest.approx(255,abs=.01)
    assert not ok[80,0]
    assert not registered(cam,z,view(),z-400,image)[1].any()
    assert stabilize(cam,z,image,[(cam,z-400,image)]).tobytes()==image.tobytes()
    with pytest.raises(ValueError):
        cam.project([0,0,5000])


def test_neighbor_mix_preserves_flat_plate():
    cam = view()
    z = np.full((160,240),3000,np.float32)
    a = Image.new("RGB",cam.size,"#505050")
    b = Image.new("RGB",cam.size,"#606060")
    assert stabilize(cam,z,a,[(cam,z,a)]).tobytes()==a.tobytes()
    assert 80 < stabilize(cam,z,a,[(cam,z,b)]).getpixel((80,80))[0] < 96


def test_ground_shadow_and_occlusion():
    cam = Camera(dict(eye_mm=[0,1500,4000],target_mm=[0,900,0],lens_mm=36),(240,160))
    foot = [0,0,0]
    x,y,_ = cam.project(foot)
    alpha = Image.new("L",cam.size)
    ImageDraw.Draw(alpha).rectangle((x-10,y-90,x+10,y),fill=255)
    z = -1500/np.minimum(cam.rays()[1],-1e-6)
    mask = cast_mask(cam,z,alpha,foot,1600,[700,-900])
    assert mask.getbbox()[2] > x+25
    assert mask.getextrema()[1] <= 108
    assert not cast_mask(cam,z/2,alpha,foot,1600,[700,-900]).getbbox()
    with pytest.raises(ValueError):
        cast_mask(cam,z,alpha,foot,1600,[900,0])


def test_contour_opt_in():
    rgb = Image.new("RGB",(96,64),"#dddddd")
    z = np.full((64,96),3000,np.float32)
    z[:,:48] = 1000
    base = shade(rgb,z)
    assert shade(rgb,z,{"contour":0}).tobytes()==base.tobytes()
    bold = shade(rgb,z,{"contour":1})
    assert np.asarray(bold).mean() < np.asarray(base).mean()
    assert bold.getpixel((4,4)) == base.getpixel((4,4))
    with pytest.raises(ValueError):
        settings({"contour":1.1})
