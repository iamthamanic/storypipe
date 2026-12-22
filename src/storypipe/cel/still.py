"""Static plate authoring. Color before compositing, optionally export vector paths."""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image
from scipy import ndimage as nd
from .plate import _guided, _line
from .regions import svg


def _palette(style):
    levels=style["levels"]
    colors=style["tones"]+style["accent"]+[style["ink"]]
    if (len(levels)+1 != len(style["tones"]) or len(levels)<1 or
            len(style["accent"])<2 or len(colors)>64 or
            not all(type(v) is int and 0<v<255 for v in levels) or
            sorted(set(levels))!=levels or style["channel"] not in ("red","green","blue")):
        raise ValueError("invalid still palette")
    if any(not isinstance(s,str) or len(s)!=6 or len(bytes.fromhex(s))!=3 for s in colors):
        raise ValueError("expected RRGGBB")
    return np.array([list(bytes.fromhex(s)) for s in colors],np.uint8)


def _clean(index,minimum):
    # Replace isolated flecks using the closest surviving component.
    small=np.zeros(index.shape,bool)
    for i in np.unique(index):
        lab,n=nd.label(index==i)
        sizes=np.bincount(lab.ravel(),minlength=n+1)
        sizes[0]=minimum
        small |= sizes[lab]<minimum
    if small.any() and not small.all():
        near=nd.distance_transform_edt(small,return_distances=False,return_indices=True)
        index[small]=index[tuple(near[:,small])]
    return index


def separate(image, depth, style):
    """Use a 16-bit, 100 m depth buffer and unlit color plate from one camera."""
    palette=_palette(style)
    z=np.asarray(depth)
    if (z.shape!=image.size[::-1] or z.dtype.kind not in 'ui' or z.dtype.itemsize<2
            or z.min()<0 or z.max()>65535 or not ((z>0)&(z<65535)).any()):
        raise ValueError("invalid depth pass")
    z=np.log(np.maximum(z.astype('f'),1))
    s=max(.65,min(image.size)/960)
    rgb=np.asarray(image.convert('RGB'),np.float32)
    luma=np.array([.25,.62,.13],np.float32)
    guide=nd.gaussian_filter(rgb@luma,1.5*s)
    size=2*round(9*s)+1
    mean=nd.uniform_filter(guide,size)
    gain=1/(nd.uniform_filter(guide*guide,size)-mean*mean+280)
    smooth=np.stack([_guided(c,guide,mean,gain,size) for c in rgb.transpose(2,0,1)],2)
    y=smooth@luma
    # Short offset in screen space, only darken nearby receivers behind a ledge.
    front=nd.minimum_filter(z,size=2*round(6*s)+1,origin=round(4*s))
    band=nd.gaussian_filter((z-front>.055).astype('f'),2*s)
    tone=y-29*(band>.55)
    index=np.searchsorted(style["levels"],tone).astype('uint8')
    k=("red","green","blue").index(style["channel"])
    chroma=smooth[:,:,k]-smooth[:,:,[i for i in range(3) if i!=k]].mean(axis=2)
    accent=chroma>np.minimum(23,5+.095*y)
    rank=np.clip((tone+chroma*.23)/255,0,1)
    index[accent]=len(style["tones"])+np.rint(rank[accent]*(len(style["accent"])-1)).astype('uint8')
    index=nd.median_filter(index,2*round(2*s)+1)
    edge=np.maximum(_line(y,2.8*s,18,40),_line(z,2*s,.006,.029))
    line=nd.gaussian_filter(edge,1.1*s)*s>.184
    index[line]=len(palette)-1
    return _clean(index,max(5,round(55*s*s))),palette


def export(image, depth, style, destination):
    index,palette=separate(image,depth,style)
    art=svg(index,palette,1.05)
    destination=Path(destination)
    destination.mkdir(parents=True,exist_ok=False)
    Image.fromarray(palette[index]).save(destination/'back.png')
    (destination/'back.svg').write_text(art,encoding='utf8')
    return index,palette


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("image","depth","style","destination"):
        cli.add_argument(key,type=Path)
    args=cli.parse_args()
    with Image.open(args.image) as image, Image.open(args.depth) as depth:
        export(image,depth,json.loads(args.style.read_text()),args.destination)
