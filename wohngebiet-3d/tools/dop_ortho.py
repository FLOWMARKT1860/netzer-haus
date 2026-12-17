"""Ground and roof textures and roof colours from the LGL-BW orthophotos (DOP20, 0.2 m, flown 2025-06-25).

Usage: python3 dop_ortho.py <dir with dop20rgb_32_*_bw_*.tif> lod2.json
Writes (next to lod2.json):
  roof_colors.json   {LoD2 id: "#rrggbb"}: typical roof colour of each building the photos cover
  ortho.json         the texture zones (local metres), the files below and the box the photos cover
  ortho_near.jpg, ortho_far.jpg   the orthophoto resampled to the local grid (ground and roofs)
  trees_dop.json     tree crowns found on the photos: [x, z, crown radius] in local metres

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
ZONES = [dict(file='ortho_near.jpg', x0=-216.0, z0=-271.0, size=512.0, px=2048),
         dict(file='ortho_far.jpg', x0=-498.0, z0=-873.0, size=1536.0, px=2048)]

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

# ---- textures: the photo resampled to the local grid, for the ground and the roofs ----
# roof faces are de-shaded face by face and graded like the roof colours; the ground gets a milder grade,
# and the cast shadows of the LoD2 buildings (morning sun) are lifted to the brightness around them.
GHAZE, GGAIN, GSAT = np.array([20.0, 20.0, 30.0]), 1.05, 1.35


def grade_ground(c):
    c = (np.asarray(c, float) - GHAZE) * GGAIN
    c = np.where(c > 150, 150 + (c - 150) * 0.6, c)          # bright paving and roads less glaring
    l = c @ [0.299, 0.587, 0.114]
    return np.clip(l[..., None] + (c - l[..., None]) * GSAT, 0, 255)


def shadow_polys(b):
    """ground shadow of a LoD2 building under the photo's sun: hull of each roof face and its projection"""
    d = -np.array([math.sin(SUN_AZ), math.cos(SUN_AZ)]) / math.tan(SUN_EL)   # shadow offset per metre of height
    out = []
    for r in b['roofs']:
        a = np.array(r)
        if len(a) < 3: continue
        h = np.maximum(a[:, 2] - b['g'], 0)[:, None]
        pts = np.vstack([a[:, :2], a[:, :2] + h * d])
        out.append(shapely.MultiPoint(pts).convex_hull)
    return out


for Z in ZONES:
    n, s = Z['px'], Z['size'] / Z['px']
    face_img = Image.new('I', (n, n), 0); df = ImageDraw.Draw(face_img)
    shad_img = Image.new('L', (n, n), 0); ds = ImageDraw.Draw(shad_img)
    gains = [1.0]
    to_px = lambda xy: [((x - Z['x0']) / s, (-y - Z['z0']) / s) for x, y in xy]
    for b in L:
        a0 = np.array(b['fp'])
        u = (a0[:, 0] - Z['x0']) / s; v = (-a0[:, 1] - Z['z0']) / s
        if u.max() < -50 or v.max() < -50 or u.min() > n + 50 or v.min() > n + 50: continue
        for g in shadow_polys(b):
            if g.geom_type == 'Polygon': ds.polygon(to_px(g.exterior.coords), fill=255)
        for r in b['roofs']:
            a = np.array(r)
            if len(a) < 3: continue
            gains.append(shade(normal(a)))
            df.polygon(to_px(a[:, :2]), fill=len(gains) - 1, outline=len(gains) - 1)
    face = np.array(face_img); gains = np.array(gains)
    roof = face > 0
    shad = ndimage.binary_dilation(np.array(shad_img) > 0, iterations=max(1, round(1.0 / s))) & ~roof
    raw = np.zeros((n, n, 3), np.float32)
    for i0 in range(0, n, 256):          # in strips to keep memory low
        ii = np.arange(i0, min(n, i0 + 256))
        gz, gx = np.meshgrid(Z['z0'] + (ii + 0.5) * s, Z['x0'] + (np.arange(n) + 0.5) * s, indexing='ij')
        E, N = utm(gx.ravel(), -gz.ravel())
        raw[ii] = np.nan_to_num(sample(E, N), nan=0).reshape(len(ii), n, 3)
    valid = raw.sum(axis=2) > 0
    # lift the cast shadows of the houses: inside the computed shadow (a little enlarged), pixels clearly darker
    # than the sunlit ground around them are brightened towards it, and their blue skylight tint is reduced
    lum = raw @ np.array([0.299, 0.587, 0.114], np.float32)
    sig = max(1.0, 4.0 / s)
    lit = (~shad & ~roof & valid).astype(np.float32)
    ref = ndimage.gaussian_filter(lum * lit, sig) / np.maximum(ndimage.gaussian_filter(lit, sig), 1e-3)
    dark = shad & (lum < 0.88 * ref)
    m = ndimage.gaussian_filter(dark.astype(np.float32), max(0.6, 0.4 / s))
    k = np.clip(ndimage.gaussian_filter(np.where(dark, ref / np.maximum(lum, 1), 1), max(0.6, 1.0 / s)), 1, 2.2) ** 0.85
    ground = raw * (1 + (k - 1) * m)[..., None] * (1 + m[..., None] * np.array([0.04, 0.0, -0.1], np.float32))
    img = grade_ground(ground)
    img[roof] = grade(raw[roof] * gains[face[roof]][:, None])
    img[~valid] = (128, 128, 128)
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).save(os.path.join(out_dir, Z['file']), quality=82, optimize=True, progressive=True)
    print(Z['file'], os.path.getsize(os.path.join(out_dir, Z['file'])) // 1024, 'KB', file=sys.stderr)

# where the photos reach, in local metres (an axis-aligned box inside the four tiles' corners)
Es = [min(e for e, n in tiles) * 1000, (max(e for e, n in tiles) + 1) * 1000]
Ns = [min(n for e, n in tiles) * 1000, (max(n for e, n in tiles) + 1) * 1000]
TI = Transformer.from_crs('EPSG:25832', 'EPSG:4326', always_xy=True)
corners = [TI.transform(e, n) for e in Es for n in Ns]
cx = [(lon - LON0) * KX for lon, lat in corners]; cz = [-(lat - LAT0) * KY for lon, lat in corners]
box = [round(max(cx[0], cx[1]), 1), round(max(cz[1], cz[3]), 1), round(min(cx[2], cx[3]), 1), round(min(cz[0], cz[2]), 1)]
json.dump({'zones': ZONES, 'cover': box}, open(os.path.join(out_dir, 'ortho.json'), 'w'))
print('cover', box, file=sys.stderr)

# ---- trees: green, dark and rough patches of the photo, split into crowns at the peaks of their distance map ----
x0, z0, x1, z1 = max(box[0], -850), max(box[1], -850), min(box[2], 850), min(box[3], 850)
st = 0.4
nx, nz = int((x1 - x0) / st), int((z1 - z0) / st)
rgb = np.zeros((nz, nx, 3), np.float32)
for i0 in range(0, nz, 512):
    ii = np.arange(i0, min(nz, i0 + 512))
    gz, gx = np.meshgrid(z0 + (ii + 0.5) * st, x0 + (np.arange(nx) + 0.5) * st, indexing='ij')
    E, N = utm(gx.ravel(), -gz.ravel())
    rgb[ii] = np.nan_to_num(sample(E, N), nan=0).reshape(len(ii), nx, 3)
R, Gc, Bc = rgb[..., 0], rgb[..., 1], rgb[..., 2]
lum = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
exg = 2 * Gc - R - Bc
rough = np.sqrt(np.maximum(ndimage.uniform_filter(lum ** 2, 5) - ndimage.uniform_filter(lum, 5) ** 2, 0))
veg = (exg > 10) & (lum < 118) & (rough > 5.5)
# no trees on roofs
bimg = Image.new('L', (nx, nz), 0); db = ImageDraw.Draw(bimg)
for b in L:
    a = np.array(b['fp'])
    db.polygon([((x - x0) / st, (-y - z0) / st) for x, y in a], fill=255)
veg &= ~ndimage.binary_dilation(np.array(bimg) > 0, iterations=2)
veg = ndimage.binary_opening(veg, iterations=1)
veg = ndimage.binary_fill_holes(ndimage.binary_closing(veg, iterations=3))
veg = ndimage.binary_opening(veg, iterations=1)
lab, nlab = ndimage.label(veg)
sizes = ndimage.sum(veg, lab, range(1, nlab + 1))
veg &= np.isin(lab, np.nonzero(sizes * st * st >= 1.2)[0] + 1)
dt = ndimage.distance_transform_edt(veg) * st
peaks = (dt == ndimage.maximum_filter(dt, size=int(2.6 / st) | 1)) & (dt >= 0.6)
pz, px_ = np.nonzero(peaks)
order = np.argsort(-dt[pz, px_])
taken = np.zeros_like(veg)
trees = []
for j in order:                      # biggest crowns first, no crown inside another
    r_, c_ = pz[j], px_[j]
    if taken[r_, c_]: continue
    rad = float(dt[r_, c_])
    k = max(1, int(rad * 0.8 / st))
    taken[max(0, r_ - k):r_ + k + 1, max(0, c_ - k):c_ + k + 1] = True
    trees.append((r_, c_, min(rad * 1.1, 7.0)))
# woods: where the canopy is closed, the peaks are sparse; fill the rest of the canopy with crowns on a loose grid
cov = np.zeros_like(veg)
yy, xx = np.ogrid[:nz, :nx]
for r_, c_, rad in trees:
    k = int(rad / st) + 1
    sl = (slice(max(0, r_ - k), r_ + k + 1), slice(max(0, c_ - k), c_ + k + 1))
    cov[sl] |= (yy[sl[0]] - r_) ** 2 + (xx[:, sl[1]] - c_) ** 2 <= (rad / st) ** 2
rng = np.random.default_rng(1860)
g = int(4.2 / st)
for r_ in range(g // 2, nz, g):
    for c_ in range(g // 2, nx, g):
        rr, cc = r_ + rng.integers(-g // 3, g // 3 + 1), c_ + rng.integers(-g // 3, g // 3 + 1)
        if 0 <= rr < nz and 0 <= cc < nx and veg[rr, cc] and not cov[rr, cc] and dt[rr, cc] >= 1.2:
            trees.append((rr, cc, float(min(dt[rr, cc] * 1.3, 3.2) + rng.uniform(0, 0.6))))
# colour of each crown, from the photo (graded like the ground), as RGB565
out = []
for r_, c_, rad in trees:
    k = max(1, int(rad * 0.6 / st))
    patch = rgb[max(0, r_ - k):r_ + k + 1, max(0, c_ - k):c_ + k + 1].reshape(-1, 3)
    patch = patch[veg[max(0, r_ - k):r_ + k + 1, max(0, c_ - k):c_ + k + 1].reshape(-1)]
    col = grade_ground(np.median(patch, axis=0) if len(patch) else rgb[r_, c_]).astype(int)
    c565 = (col[0] >> 3) << 11 | (col[1] >> 2) << 5 | (col[2] >> 3)
    out.append([round(x0 + (c_ + 0.5) * st, 1), round(z0 + (r_ + 0.5) * st, 1), round(rad, 1), int(c565) or 1])
trees = out
json.dump(trees, open(os.path.join(out_dir, 'trees_dop.json'), 'w'), separators=(',', ':'))
print('trees found', len(trees), 'box', [x0, z0, x1, z1], file=sys.stderr)
