"""Offline StoryPipe set exports. One fixed upright actor mark per build, Y up."""
import argparse
import base64
import io
import json
import math
from pathlib import Path
import numpy as np
from PIL import Image
from .still import export, separate
from .tracking import Camera
from ..library import Library
from ..util import save_json


def decode(layer, size):
    def read(value):
        prefix="data:image/png;base64,"
        if not value.startswith(prefix):
            raise ValueError("expected PNG")
        with Image.open(io.BytesIO(base64.b64decode(value[len(prefix):],validate=True))) as im:
            if im.size != tuple(size) or im.format!="PNG":
                raise ValueError("mismatched plate")
            return im.convert("RGB")
    color=read(layer["color"])
    rg=np.asarray(read(layer["z"]),np.uint16)
    z=rg[:,:,0]*256+rg[:,:,1]
    return color,z


def bearing(eye, foot, facing=0):
    """Positive actor yaw faces +X. A camera on +X sees the left-looking drawing."""
    dx,_,dz=np.asarray(eye)-foot
    if math.hypot(dx,dz)<1:
        raise ValueError("camera on actor mark")
    delta=(math.degrees(math.atan2(dx,dz))-facing+180)%360-180
    if not math.isfinite(delta):
        raise ValueError("invalid bearing")
    side='left' if delta>0 else 'right'
    if abs(delta)<22.5:
        return 'front'
    if abs(delta)<67.5:
        return 'three_quarter_'+side
    if abs(delta)<112.5:
        return 'profile_'+side
    if abs(delta)<157.5:
        return 'back_three_quarter_'+side
    return 'back'


def occlusion(cam,z_mm,foot):
    # Intersect screen rays with a vertical billboard through the actor's feet.
    # A small inset prevents the floor from clipping the soles.
    normal=np.asarray(foot,dtype=float)-cam.eye
    normal[1]=0
    rx,_,rz=cam.rays()
    denominator=normal[0]*rx+normal[2]*rz
    actor_z=np.dot(normal,normal)/np.maximum(denominator,1e-6)
    return (denominator>0)&(z_mm<actor_z-18)&(z_mm>0)&(z_mm<99999)


def build(data,style,out,foot=(0,0,0),height=1730,facing=0):
    size=data["size"]
    if (data["schema"]!="storypipe.set/1" or len(size)!=2 or
            not all(type(v) is int and 64<=v<=4096 for v in size) or
            not 1<=len(data["views"])==len(data["frames"])<=24 or
            len(foot)!=3 or not np.isfinite(foot).all() or not 1<=height<=50000):
        raise ValueError("bad set")
    expected=[i for i,m in enumerate(data["models"]) if m["role"]=="moving"]
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    raster,vector,marks={},{},{}
    for n,(view,frame) in enumerate(zip(data['views'],data['frames'])):
        if [m["index"] for m in frame['moving']]!=expected:
            raise ValueError("incomplete movable layers")
        key=f"view_{n:02}"
        folder=out/key
        cam=Camera(view,size)
        color,z=decode(frame["back"],size)
        index,colors=export(color,Image.fromarray(z),style,folder)
        Image.fromarray(z).save(folder/'depth.png')
        base=Image.fromarray(colors[index])
        scene=base.copy()
        nearest=z.copy()
        for layer in frame['moving']:
            img,dist=decode(layer,size)
            if np.any(dist<65535):
                ids,pal=separate(img,Image.fromarray(dist),style)
                prop=Image.fromarray(pal[ids])
            else:
                prop=Image.new('RGB',tuple(size))
            prop.putalpha(Image.fromarray((dist<65535).astype('uint8')*255))
            prop.save(folder/f"prop-{layer['index']}.png")
            Image.fromarray(dist).save(folder/f"prop-{layer['index']}-depth.png")
            scene.paste(prop,mask=Image.fromarray((dist<nearest).astype('uint8')*255))
            nearest=np.minimum(nearest,dist)
        if expected:
            scene.save(folder/'assembled.png')
        front=scene.copy()
        mask=occlusion(cam,nearest.astype('f')*(100000/65535),foot)
        front.putalpha(Image.fromarray(mask.astype('uint8')*255))
        front.save(folder/'foreground.png')
        raster[key]=dict(back=key+('/assembled.png' if expected else '/back.png'),foreground=key+'/foreground.png')
        if not expected:
            vector[key]=dict(back=key+'/back.svg',foreground=key+'/foreground.png')
        marks[key]=dict(angle=bearing(cam.eye,foot,facing),foot=cam.project(foot),
                        head=cam.project(np.asarray(foot)+[0,height,0]),camera=view)
    def asset(views):
        return dict(status='draft',source='local set capture',viewBox=[0,0,*size],views=views)
    bgs={'set_flat':asset(raster)}
    if vector:
        bgs['set_vector']=asset(vector)
    save_json(out/'marks.json',marks)
    save_json(out/'set.json',{k:v for k,v in data.items() if k!='frames'})
    save_json(out/'manifest.json',dict(schema_version='1.0',backgrounds=bgs))
    Library(out).write_index()
    return marks


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('plates','style','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--foot',type=float,nargs=3,default=[0,0,0])
    p.add_argument('--height',type=float,default=1730)
    p.add_argument('--facing',type=float,default=0)
    a=p.parse_args()
    build(json.loads(a.plates.read_text()),json.loads(a.style.read_text()),a.out,a.foot,a.height,a.facing)
