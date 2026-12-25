import numpy as np
import pytest
import base64, io
from PIL import Image
from storypipe.cel.sets import bearing, build, decode, occlusion, Camera


def layer(z,color):
    def png(c):
        buf=io.BytesIO()
        Image.new('RGB',(96,64),c).save(buf,'PNG')
        return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
    return dict(z=png((z>>8,z&255,0)),color=png(color))


from storypipe.cel.sequence import render


def test_sequence(tmp_path):
    p=dict(eye_mm=[0,1000,3500],target_mm=[0,1000,0],lens_mm=40)
    data=dict(schema='storypipe.set/1',size=[96,64],models=[dict(role='static')],views=[p],
              frames=[dict(back=layer(5000,'white'),moving=[])])
    style=dict(tones=['000000','ffffff'],levels=[125],accent=['102030','3090bf'],channel='blue',ink='111111')
    cache=tmp_path/'cache'
    for c in ('red','blue'):
        Image.new('RGBA',(10,20),c).save(tmp_path/(c+'.png'))
    a=dict(id='a',foot=[0,0,500],height=1700,views={'front':'red.png'},anchors={'hand':[0,0,-500]})
    b=dict(id='b',foot=[0,0,0],height=1700,views={'front':'blue.png'},anchors={'grip':[0,0,0]})
    shot=dict(view=0,items=[a,b],contacts=[dict(a=['a','hand'],b=['b','grip'],mm=2)])
    def draw():
        return render(data,style,shot,cache,tmp_path)[0].getpixel((48,32))[:3]
    assert draw()==(255,0,0)
    a['foot'][2]+=10
    with pytest.raises(ValueError,match='contact'):
        draw()
    assert len(list(cache.iterdir()))==1
    shot['contacts']=[]
    data['frames'][0]['back']=layer(2100,'white')
    assert draw()==(255,0,0)
    a['foot'][2]=-600
    assert draw()==(255,255,255)
    assert len(list(cache.iterdir()))==2
    a['facing']=180
    with pytest.raises(ValueError,match='missing back'):
        draw()
    a['facing']=0
    b['attach']=['a','hand','grip']
    shot['items']=[a,b]
    _,marks=render(data,style,shot,cache,tmp_path)
    assert marks['b']['foot']==[0,0,-1100]
    shot['items'].reverse()
    with pytest.raises(ValueError,match='parent'):
        draw()
