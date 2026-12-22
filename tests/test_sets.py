import numpy as np
import pytest
import base64, io
from PIL import Image
from storypipe.cel.sets import bearing, build, decode, occlusion, Camera


@pytest.mark.parametrize('point,expected', [([0,5,50],'front'),([30,5,30],'three_quarter_left'),
    ([-30,5,30],'three_quarter_right'),([30,0,0],'profile_left'),([0,0,-100],'back')])
def test_bearing(point,expected):
    assert bearing(point,[0,0,0])==expected
    assert bearing([0,0,50],[0,0,0],90)=='profile_right'


def layer(z,color):
    def png(c):
        buf=io.BytesIO()
        Image.new('RGB',(96,64),c).save(buf,'PNG')
        return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
    return dict(z=png((z>>8,z&255,0)),color=png(color))


def test_set(tmp_path):
    p=dict(eye_mm=[0,1000,3500],target_mm=[0,1000,0],lens_mm=40)
    data=dict(schema='storypipe.set/1',size=[96,64],models=[dict(role='static')],views=[p],
              frames=[dict(back=layer(5000,'white'),moving=[])])
    style=dict(tones=['000000','ffffff'],levels=[125],accent=['102030','3090bf'],channel='blue',ink='111111')
    root=tmp_path/'a'
    assert build(data,style,root)['view_00']['angle']=='front'
    assert Image.open(root/'view_00/foreground.png').getchannel('A').getextrema()==(0,0)
    assert np.asarray(Image.open(root/'view_00/depth.png')).max()==5000
    data['models'].append(dict(role='moving'))
    with pytest.raises(ValueError):
        build(data,style,tmp_path/'broken')
    data['frames'][0]['moving']=[dict(index=1,**layer(1200,'black'))]
    build(data,style,tmp_path/'b')
    assert Image.open(tmp_path/'b/view_00/foreground.png').getchannel('A').getextrema()==(255,255)
    assert Image.open(tmp_path/'b/view_00/assembled.png').getpixel((10,20))==(0,0,0)
    assert (root/'view_00/back.svg').read_bytes()==(tmp_path/'b/view_00/back.svg').read_bytes()
