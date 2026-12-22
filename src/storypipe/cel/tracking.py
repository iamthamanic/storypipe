"""Static filmsets. Y up, millimetres, 36 mm horizontal sensor, no camera roll."""
import numpy as np
from PIL import Image
from scipy import ndimage as nd


class Camera:
    def __init__(self, frame, size):
        self.size = tuple(size)
        self.eye = np.asarray(frame["eye_mm"], dtype=float)
        self.f = float(frame["lens_mm"]) * size[0] / 36
        forward = np.asarray(frame["target_mm"], dtype=float) - self.eye
        right = np.cross(forward, [0, 1, 0])
        if not (np.isfinite([*forward, *self.eye, self.f]).all()
                and self.f > 0 and np.linalg.norm(right) > 1e-6):
            raise ValueError("invalid or vertical camera")
        right /= np.linalg.norm(right)
        forward /= np.linalg.norm(forward)
        self.axes = np.array([right, np.cross(forward, right), forward])

    def project(self, point):
        x, y, z = self.axes @ (np.asarray(point) - self.eye)
        if z <= 0:
            raise ValueError("behind camera")
        w, h = self.size
        return w/2 + x*self.f/z, h/2 + y*self.f/z, z

    def rays(self):
        w, h = self.size
        y, x = np.indices((h, w), dtype=np.float32)
        r, d, f = self.axes.astype(np.float32)
        return tuple(f[i]+r[i]*((x+.5-w/2)/self.f)+d[i]*((y+.5-h/2)/self.f)
                     for i in range(3))


def registered(camera, z, other, other_z, image):
    """Sample a nearby static plate, rejecting hidden and off-screen points."""
    w, h = camera.size
    if (image.size != other.size or z.shape != (h,w)
            or other_z.shape != other.size[::-1]):
        raise ValueError("inconsistent buffers")
    xyz = [a*z+b for a,b in zip(camera.rays(), (camera.eye-other.eye).astype('f'))]
    x, y, depth = [sum(a*b for a,b in zip(axis,xyz)) for axis in other.axes.astype('f')]
    scale = other.f / np.maximum(depth, 1)
    uv = (y*scale+other.size[1]/2-.5, x*scale+other.size[0]/2-.5)
    sample = nd.map_coordinates(other_z, uv, order=0, cval=-1)
    valid = (z>0)&(z<99999)&(depth>0)&(sample>0)&(np.abs(sample-depth)<np.maximum(25,.015*depth))
    rgb = np.asarray(image.convert("RGB"), np.float32)
    return np.stack([nd.map_coordinates(c, uv, order=1) for c in rgb.transpose(2,0,1)],2), valid


def stabilize(camera, z, image, neighbors):
    """One finite, non-recursive pass. Supply raw adjacent RGB plates of this shot."""
    if image.size != camera.size:
        raise ValueError("image size")
    base = np.asarray(image.convert("RGB"), np.float32)
    total = base.copy()
    weight = np.ones(z.shape, np.float32)
    for neighbor in neighbors:
        rgb, valid = registered(camera, z, *neighbor)
        k = valid * np.exp(-np.mean((rgb-base)**2, axis=2)/4800)
        total += k[:,:,None]*rgb
        weight += k
    return Image.fromarray((total/weight[:,:,None]+.5).astype('uint8'))


def cast_mask(camera, z, silhouette, foot, height, run, opacity=.42):
    """Project a camera-facing sprite's alpha onto a horizontal ground receiver.
    run is the signed (X,Z) displacement of its head shadow in world mm.
    """
    if (silhouette.mode != "L" or camera.size != silhouette.size
            or z.shape != camera.size[::-1] or not 0 <= opacity <= 1
            or not np.isfinite([*foot,height,*run]).all()
            or height <= 0 or foot[1] >= camera.eye[1]):
        raise ValueError("invalid cast parameters")
    x, y, _ = camera.project(foot)
    top = camera.project(np.asarray(foot)+[0,height,0])[1]
    right = camera.axes[0,[0,2]]
    basis = np.column_stack((right,run))
    if abs(np.linalg.det(basis)) < 1e-5:
        raise ValueError("edge-on shadow")
    a,b = np.linalg.inv(basis).astype('f')
    rx,ry,rz = camera.rays()
    distance = (foot[1]-camera.eye[1])/np.minimum(ry,-1e-5)
    dx = camera.eye[0]-foot[0]+distance*rx
    dz = camera.eye[2]-foot[2]+distance*rz
    # Match the sprite's vertical scale and let the camera project the floor.
    u = x+(a[0]*dx+a[1]*dz)*(y-top)/height
    v = y-(b[0]*dx+b[1]*dz)*(y-top)
    mask = nd.map_coordinates(np.asarray(silhouette,np.float32),(v-.5,u-.5),order=1)
    mask = nd.gaussian_filter(mask, max(.7, camera.size[0]/740))
    visible = (ry<0)&(z>0)&(abs(z-distance)<np.maximum(95,.055*distance))
    return Image.fromarray((opacity*mask*visible+.5).astype('uint8'))
