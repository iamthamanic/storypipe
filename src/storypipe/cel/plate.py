"""Deterministic depth-assisted background inking for opaque RGB plates."""
import numpy as np
from PIL import Image
from scipy import ndimage as nd


def settings(options):
    p = dict(ramp=["252532","454755","6c7584","96a3b2","b9c9d0","e1e4dc","fff7e2"],
             ink="242332", saturation=1.15, strength=.82, width=1.0, contour=0.0)
    if not isinstance(options,dict) or set(options)-set(p):
        raise ValueError("invalid cel options")
    p.update(options)
    if not isinstance(p["ramp"],list) or not 3 <= len(p["ramp"]) <= 16:
        raise ValueError("cel ramp needs 3–16 colors")
    for color in [p["ink"],*p["ramp"]]:
        if not isinstance(color,str) or len(color)!=6 or any(c not in "0123456789abcdefABCDEF" for c in color):
            raise ValueError("expected RRGGBB")
    for key,lo,hi in [("saturation",0,2),("strength",0,1),("width",.5,2),("contour",0,1)]:
        if type(p[key]) not in (int,float) or not lo <= p[key] <= hi:
            raise ValueError("invalid "+key)
    return p


def _smooth(x):
    x=np.clip(x,0,1)
    return x*x*(3-2*x)


def _color(s):
    return np.array(list(bytes.fromhex(s)),dtype=np.float32)


def _guided(channel,guide,mean,gain,radius):
    # Local regression keeps large edges while suppressing small texture changes.
    avg=lambda a:nd.uniform_filter(a,radius)
    base=avg(channel)
    slope=(avg(channel*guide)-mean*base)*gain
    return avg(slope)*guide+avg(base-slope*mean)


def _line(signal,sigma,low,high):
    dx=nd.gaussian_filter(signal,sigma,order=(0,1))
    dy=nd.gaussian_filter(signal,sigma,order=(1,0))
    mag=np.hypot(dx,dy)
    # Thin the gradients along the dominant normal. Suppress flat plateaus.
    axis=np.abs(dx)>np.abs(dy)
    before=np.where(axis,np.roll(mag,1,1),np.roll(mag,1,0))
    after=np.where(axis,np.roll(mag,-1,1),np.roll(mag,-1,0))
    peak=(mag>before)&(mag>=after)
    peak[[0,-1],:]=False
    peak[:,[0,-1]]=False
    return peak*_smooth((mag*sigma-low)/(high-low))


def shade(image,depth_mm,options=None):
    """Fixed color mapping and image/depth contours, independent of shot history."""
    p=settings({} if options is None else options)
    rgb=np.asarray(image.convert("RGB"),dtype=np.float32)
    if depth_mm.shape!=rgb.shape[:2]:
        raise ValueError("depth size")
    factor=max(.85,min(rgb.shape[:2])/720)
    radius=2*round(5*factor)+1
    lum=rgb@np.array([.25,.62,.13],np.float32)
    guide=nd.gaussian_filter(lum,1.15*factor)
    mean=nd.uniform_filter(guide,radius)
    gain=1/(nd.uniform_filter(guide*guide,radius)-mean*mean+145)
    for c in range(3):
        rgb[:,:,c]=_guided(rgb[:,:,c],guide,mean,gain,radius)
    y=rgb@np.array([.25,.62,.13],np.float32)
    ramp=np.stack([_color(x) for x in p["ramp"]])
    rank=np.clip((y-10)/220,0,1)*(len(ramp)-1)
    lower=rank.astype(np.int32)
    t=rank-lower.astype(np.float32)
    blend=(.19*t+.81*_smooth((t-.36)/.28))[:,:,None]
    tone=ramp[lower]*(1-blend)+ramp[np.minimum(lower+1,len(ramp)-1)]*blend
    chroma=rgb-y[:,:,None]
    # Keep the original hue of strongly colored objects under the palette tint.
    local=_smooth((np.ptp(chroma,axis=2)-8)/30)[:,:,None]
    neutral=tone.mean(axis=2,keepdims=True)
    fill=tone+(neutral-tone)*local*.72+chroma*p["saturation"]
    # Log depth lets a near and a far object of equal relative relief draw similar lines.
    depth=np.log(np.maximum(depth_mm,1))
    edge=np.maximum(_line(y,1.2*factor,5,20),_line(depth,1.1*factor,.009,.048))
    width=p["width"]*factor
    ink=np.clip(nd.gaussian_filter(edge,.63*width)*1.78*width,0,1)*p["strength"]
    if p["contour"]:
        # Broaden structural edges without thickening high-frequency texture.
        shape=np.maximum(_line(depth,1.35*factor,.005,.033),
                         _line(y,1.8*factor,12,32))
        stroke=nd.maximum_filter(shape,2*max(1,round(factor))+1)
        stroke=nd.gaussian_filter(stroke,.62*factor)
        ink=np.maximum(ink,stroke*p["contour"])
    out=fill+(_color(p["ink"])-fill)*ink[:,:,None]
    return Image.fromarray(np.clip(out+.5,0,255).astype(np.uint8))
