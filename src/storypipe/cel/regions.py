"""Path-only SVG for indexed stills. Trace directed pixel boundaries, including holes."""
from collections import defaultdict
import numpy as np


def _loops(mask):
    h,w = mask.shape
    field = np.pad(mask,1)
    edges = defaultdict(list)
    for dx,dy,sx,sy in [(1,0,0,0),(0,1,1,0),(-1,0,1,1),(0,-1,0,1)]:
        other = field[1-dx:1-dx+h,1+dy:1+dy+w]
        ys,xs = np.nonzero(mask & ~other)
        for x,y in zip((xs+sx).tolist(),(ys+sy).tolist()):
            edges[x,y].append((x+dx,y+dy))
    while edges:
        start = next(iter(edges))
        p = start
        path = [p]
        while True:
            choices = edges[p]
            if len(choices)>1 and len(path)>1:
                # A diagonal touch should not connect separate islands.
                x,y = path[-2]
                right = (p[0]-(p[1]-y),p[1]+(p[0]-x))
                q = right if right in choices else choices[-1]
                choices.remove(q)
            else:
                q = choices.pop()
            if not choices:
                del edges[p]
            path.append(q)
            if q==start:
                break
            p=q
        yield path


def _simplify(points, tolerance):
    # Iterative Douglas-Peucker. Split closed curves before reducing segments.
    pivot = max(range(len(points)),key=lambda i: sum((a-b)**2 for a,b in zip(points[i],points[0])))
    stack = [(pivot,len(points)-1),(0,pivot)]
    result=[]
    while stack:
        i,j = stack.pop()
        x,y = points[i]
        dx,dy = points[j][0]-x,points[j][1]-y
        peak,k=0,i
        for n in range(i+1,j):
            a,b = points[n]
            error=abs((a-x)*dy-(b-y)*dx)
            if error>peak:
                peak,k=error,n
        if peak*peak > tolerance*tolerance*(dx*dx+dy*dy):
            stack.extend([(k,j),(i,k)])
        else:
            result.append(points[i])
    return result if len(result)>=3 else points[:-1]


def svg(index, palette, tolerance=1.1):
    """Emit one even-odd compound path per used color, broad fills first."""
    if index.ndim!=2 or not index.size or index.dtype.kind not in 'ui':
        raise ValueError("expected integer color indices")
    if not 0<=tolerance<=3 or index.min()<0 or index.max()>=len(palette):
        raise ValueError("invalid index or tolerance")
    colors=np.asarray(palette)
    if (colors.shape!=(len(colors),3) or colors.dtype.kind not in 'ui'
            or colors.min()<0 or colors.max()>255 or len(colors)>64):
        raise ValueError("expected up to 64 RGB triplets")
    h,w=index.shape
    order=sorted(np.unique(index,return_counts=True)[0],key=lambda i:-int((index==i).sum()))
    paint=['#%02x%02x%02x'%tuple(c) for c in colors]
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
           f'<path fill="{paint[order[0]]}" d="M0 0H{w}V{h}H0Z"/>']
    # Underlap hides subpixel seams when adjacent simplified paths diverge.
    for i in order[1:]:
        paths=[]
        for loop in _loops(index==i):
            pts=_simplify(loop,tolerance)
            paths.append('M'+' '.join(f'{x} {y}' for x,y in pts)+'Z')
        stroke=min(1.,tolerance)
        parts.append(f'<path fill="{paint[i]}" fill-rule="evenodd" stroke="{paint[i]}" '
                     f'stroke-width="{stroke}" stroke-linejoin="round" d="{"".join(paths)}"/>')
    return '\n'.join(parts+['</svg>'])
