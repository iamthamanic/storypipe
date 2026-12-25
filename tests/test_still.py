import io
import xml.etree.ElementTree as ET

import cairosvg
import numpy as np
from PIL import Image
import pytest

from storypipe.cel.regions import svg
from storypipe.cel.still import separate, export
from storypipe.filmsets import plan
from storypipe.svgsafe import sanitize_text

STYLE=dict(tones=['000000','ffffff'],levels=[125],accent=['102030','3090bf'],
           channel='blue',ink='111111')


def test_capture_opt_in():
    data=dict(schema='storypipe.filmset/1',id='room',resolution=[128,128],
              shots=[dict(id='pose',eye_mm=[0,0,500],target_mm=[0,0,0])])
    assert plan(data)==plan(dict(data,capture='albedo'))
    with pytest.raises(ValueError):
        plan(dict(data,capture='unknown'))


def test_holes_islands_border_and_diagonal_contacts():
    index=np.zeros((24,36),dtype=np.uint8)
    index[0:9,0:9]=1
    index[2:6,2:6]=0
    index[3,3]=1
    index[9:11,9:11]=1
    index[23,35]=2
    colors=np.array([[80,99,115],[240,198,33],[60,10,10]],dtype=np.uint8)
    text=svg(index,colors,0)
    sanitize_text(text,'scene')
    actual=np.asarray(Image.open(io.BytesIO(cairosvg.svg2png(bytestring=text.encode()))).convert('RGB'))
    assert np.array_equal(actual,colors[index])
    assert '<image' not in text and text.count('<path')==3


def test_repeatable_plate(tmp_path):
    rgb=Image.new('RGB',(90,64),'white')
    rgb.paste('#1188ff',(20,0,60,64))
    z=Image.fromarray(np.full((64,90),2700,np.uint16))
    for label in ('first','second'):
        export(rgb,z,STYLE,tmp_path/label)
    for name in ('back.png','back.svg'):
        assert (tmp_path/'first'/name).read_bytes()==(tmp_path/'second'/name).read_bytes()
    with pytest.raises(FileExistsError):
        export(rgb,z,STYLE,tmp_path/'first')


@pytest.mark.parametrize('bad',[dict(ink='qwerty'),dict(levels=[0]),dict(channel='any'),dict(accent=[])])
def test_bad_palette(bad):
    with pytest.raises(ValueError):
        separate(Image.new('RGB',(64,64)),Image.new('I',(64,64),1000),dict(STYLE,**bad))


@pytest.mark.parametrize('z',[Image.new('L',(64,64),20),Image.new('I',(65,64),2500),
                              Image.new('I',(64,64),65535)])
def test_bad_depth(z):
    with pytest.raises(ValueError):
        separate(Image.new('RGB',(64,64)),z,STYLE)
