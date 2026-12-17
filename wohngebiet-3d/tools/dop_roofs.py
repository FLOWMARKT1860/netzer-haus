"""Roof colours and roof textures from the LGL-BW orthophotos (DOP20, 0.2 m, flown 2025-06-25).

Usage: python3 dop_roofs.py <dir with dop20rgb_32_*_bw_*.tif> lod2.json
Writes (next to lod2.json):
  roof_colors.json   {LoD2 id: "#rrggbb"}: typical roof colour of each building the photos cover
  roof_tex.json      the texture zones (local metres) and the files below
  roofs_near.jpg, roofs_far.jpg   orthophoto of the roofs only, resampled to the local grid

The photos were flown in the morning: each roof face carries the sun's shading. It is divided out
(sun direction fitted from pairs of gable faces: azimuth 116 deg, elevation 45 deg, ambient = direct),
so that the 3D lighting does not shade the roofs twice. Source: LGL-BW, dl-de/by-2.0.
"""
import sys, os, re, json, math, glob
import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from scipy import ndimage
import shapely
from shapely.geometry import Polygon

Image.MAX_IMAGE_PIXELS = None
LAT0, LON0 = 48.00198, 9.50019
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110574.0
T = Transformer.from_crs('EPSG:4326', 'EPSG:25832', always_xy=True)
SUN_AZ, SUN_EL, AMB = math.radians(115.7), math.radians(45.4), 1.0
SUN = np.array([math.sin(SUN_AZ) * math.cos(SUN_EL), math.cos(SUN_AZ) * math.cos(SUN_EL), math.sin(SUN_EL)])
FLAT = AMB + SUN[2]
# texture zones: x0, z0 (north-west corner, local x east / z south), size in metres, pixels
ZONES = [dict(file='roofs_near.jpg', x0=-216.0, z0=-271.0, size=512.0, px=2048),
         dict(file='roofs_far.jpg', x0=-498.0, z0=-873.0, size=1536.0, px=2048)]

dop_dir, lod2_path = sys.argv[1], sys.argv[2]
out_dir = os.path.dirname(os.path.abspath(lod2_path))
tiles = {}
for f in glob.glob(os.path.join(dop_dir, 'dop20rgb_32_*_*_1_bw_*.tif')):
    m = re.search(r'dop20rgb_32_(\d+)_(\d+)_1_bw', os.path.basename(f))
    tiles[(int(m.group(1)), int(m.group(2)))] = f
cache = {}
def tile(e, n):
    k = (e, n)
    if k not in cache:
        cache[k] = np.asarray(Image.open(tiles[k]).convert('RGB')) if k in tiles else None
    return cache[k]


def sample(E, N):
    """bilinear RGB at UTM points (nan outside the photos)"""
    E = np.asarray(E, float); N = np.asarray(N, float)
    out = np.full(E.shape + (3,), np.nan)
    ke, kn = np.floor(E / 1000).astype(int), np.floor(N / 1000).astype(int)
    for e, n in set(zip(ke.ravel().tolist(), kn.ravel().tolist())):
        a = tile(e, n)
        if a is None: continue
        sel = (ke == e) & (kn == n)
        c = (E[sel] - e * 1000) / 0.2 - 0.5; r = ((n + 1) * 1000 - N[sel]) / 0.2 - 0.5
        c = np.clip(c, 0, 4998.999); r = np.clip(r, 0, 4998.999)
        c0, r0 = c.astype(int), r.astype(int); dc, dr = (c - c0)[:, None], (r - r0)[:, None]
        out[sel] = (a[r0, c0] * (1 - dc) * (1 - dr) + a[r0, c0 + 1] * dc * (1 - dr)
                    + a[r0 + 1, c0] * (1 - dc) * dr + a[r0 + 1, c0 + 1] * dc * dr)
    return out


def utm(x, north):
    return T.transform(LON0 + np.asarray(x) / KX, LAT0 + np.asarray(north) / KY)


def normal(a):
    n = np.zeros(3)
    for i in range(len(a)):
        p, q = a[i], a[(i + 1) % len(a)]
        n += [(p[1] - q[1]) * (p[2] + q[2]), (p[2] - q[2]) * (p[0] + q[0]), (p[0] - q[0]) * (p[1] + q[1])]
    n /= np.linalg.norm(n) or 1
    return -n if n[2] < 0 else n


HAZE, GAIN, SAT = np.array([84.0, 84.0, 96.0]), 1.4, 1.3


def grade(c):
    """take out the haze of the aerial photo and restore contrast and saturation
    (calibrated on roofs seen on the drone photos: anthracite #45494e, red tiles #d4572f)"""
    c = (np.asarray(c, float) - HAZE) * GAIN
    l = c @ [0.299, 0.587, 0.114]
    return np.clip(l[..., None] + (c - l[..., None]) * SAT, 0, 255)


def shade(n):
    return FLAT / (AMB + max(0.0, float(n @ SUN)))


L = json.load(open(lod2_path))
# ---- roof colour per building: median of the de-shaded roof pixels (sampled on a 0.4 m grid) ----
colors = {}
for b in L:
    pix, wts = [], []
    for r in b['roofs']:
        a = np.array(r)
        if len(a) < 3: continue
        x0, y0, x1, y1 = a[:, 0].min(), a[:, 1].min(), a[:, 0].max(), a[:, 1].max()
        gx, gy = np.meshgrid(np.arange(x0 + 0.2, x1, 0.4), np.arange(y0 + 0.2, y1, 0.4))
        if gx.size == 0: continue
        poly = Polygon(a[:, :2]).buffer(-0.3)
        if poly.is_empty: continue
        inside = shapely.contains_xy(poly, gx.ravel(), gy.ravel())
        if inside.sum() < 3: continue
        E, N = utm(gx.ravel()[inside], gy.ravel()[inside])
        s = sample(E, N)
        s = s[~np.isnan(s[:, 0])]
        if len(s): pix.append(s * shade(normal(a)))
    if pix:
        p = np.concatenate(pix)
        if len(p) >= 20:
            c = grade(np.median(p, axis=0)).astype(int)
            colors[b['id']] = '#%02x%02x%02x' % tuple(c)
json.dump(colors, open(os.path.join(out_dir, 'roof_colors.json'), 'w'), separators=(',', ':'))
print('roof colours', len(colors), file=sys.stderr)

# ---- roof textures: the photo resampled to the local grid, roofs only, de-shaded face by face ----
for Z in ZONES:
    n, s = Z['px'], Z['size'] / Z['px']
    face_img = Image.new('I', (n, n), 0)
    d = ImageDraw.Draw(face_img)
    gains = [1.0]
    for b in L:
        for r in b['roofs']:
            a = np.array(r)
            if len(a) < 3: continue
            u = (a[:, 0] - Z['x0']) / s; v = (-a[:, 1] - Z['z0']) / s
            if u.max() < 0 or v.max() < 0 or u.min() > n or v.min() > n: continue
            gains.append(shade(normal(a)))
            d.polygon(list(zip(u, v)), fill=len(gains) - 1, outline=len(gains) - 1)
    face = np.array(face_img)
    gains = np.array(gains)
    img = np.zeros((n, n, 3), np.float32)
    for i0 in range(0, n, 256):          # in strips to keep memory low
        ii = np.arange(i0, min(n, i0 + 256))
        gz, gx = np.meshgrid(Z['z0'] + (ii + 0.5) * s, Z['x0'] + (np.arange(n) + 0.5) * s, indexing='ij')
        m = face[ii] > 0
        if not m.any(): continue
        E, N = utm(gx[m], -gz[m])
        rgb = grade(sample(E, N) * gains[face[ii][m]][:, None])
        strip = img[ii]; strip[m] = np.nan_to_num(rgb, nan=128); img[ii] = strip
    roof = face > 0
    # pad the roofs outwards with their own edge colour, so filtering does not pull in black
    dist, (ri, ci) = ndimage.distance_transform_edt(~roof, return_indices=True)
    img = img[ri, ci]
    img[dist > 6] = (60, 60, 60)
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).save(os.path.join(out_dir, Z['file']), quality=84, optimize=True, progressive=True)
    print(Z['file'], os.path.getsize(os.path.join(out_dir, Z['file'])) // 1024, 'KB', file=sys.stderr)
json.dump({'zones': ZONES}, open(os.path.join(out_dir, 'roof_tex.json'), 'w'))
