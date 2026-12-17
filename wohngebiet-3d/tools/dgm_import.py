"""Read LGL-BW height models (DGM1 terrain or DOM1 surface, 1 m grid, UTM32 / DHHN2016) into one array.

Usage: python3 dgm_import.py dgm1.npz dgm1_32_535_5316_2_bw.zip dgm1_32_537_5316_2_bw.zip ...
       python3 dgm_import.py dom1.npz dom1_32_535_5316_2_bw.zip ...
DGM1 comes as XYZ text, DOM1 as float TIFF (with .tfw); both are read straight from the zips.
Writes an .npz with h (float32, row 0 = north, NaN where no tile), e0 (west edge), n1 (north edge).
Source: LGL-BW, www.lgl-bw.de, Datenlizenz Deutschland - Namensnennung 2.0.
"""
import sys, re, io, zipfile
import numpy as np
from PIL import Image


def from_xyz(raw, e, k):
    v = np.array(raw.split(), dtype=np.float64).reshape(-1, 3)
    c = np.floor(v[:, 0] - e * 1000).astype(int); r = np.floor((k + 1) * 1000 - v[:, 1]).astype(int)
    ok = (c >= 0) & (c < 1000) & (r >= 0) & (r < 1000)
    a = np.full((1000, 1000), np.nan, np.float32)
    a[r[ok], c[ok]] = v[ok, 2]
    return a


def from_tif(raw, tfw, e, k):
    a = np.asarray(Image.open(io.BytesIO(raw)), dtype=np.float32)
    t = [float(s) for s in tfw.split()]
    # world file: pixel size, rotation, rotation, -pixel size, centre x / y of the top-left pixel
    if a.shape != (1000, 1000) or t[0] != 1 or t[3] != -1 or t[4] != e * 1000 + .5 or t[5] != (k + 1) * 1000 - .5:
        raise SystemExit('unexpected tile layout %s %s' % (a.shape, t))
    a = a.copy(); a[(a < -1000) | (a > 9000)] = np.nan   # nodata
    return a


tiles = {}
for p in sys.argv[2:]:
    with zipfile.ZipFile(p) as z:
        for n in z.namelist():
            m = re.search(r'(?:dgm1|dom1)_32_(\d+)_(\d+)_1_bw[^/]*\.(xyz|tif)$', n)
            if not m:
                continue
            e, k = int(m.group(1)), int(m.group(2))
            if m.group(3) == 'xyz':
                a = from_xyz(z.read(n), e, k)
            else:
                a = from_tif(z.read(n), z.read(n[:-4] + '.tfw'), e, k)
            tiles[(e, k)] = a
            print(n.split('/')[-1], 'height', np.nanmin(a), np.nanmax(a), 'gaps', int(np.isnan(a).sum()), file=sys.stderr)
es = [e for e, k in tiles]; ks = [k for e, k in tiles]
e0, e1, k0, k1 = min(es), max(es), min(ks), max(ks)
h = np.full(((k1 - k0 + 1) * 1000, (e1 - e0 + 1) * 1000), np.nan, np.float32)
for (e, k), a in tiles.items():
    r0 = (k1 - k) * 1000; c0 = (e - e0) * 1000
    h[r0:r0 + 1000, c0:c0 + 1000] = a
np.savez_compressed(sys.argv[1], h=h, e0=e0 * 1000.0, n1=(k1 + 1) * 1000.0)
print(sys.argv[1], h.shape, 'west', e0 * 1000, 'north', (k1 + 1) * 1000, file=sys.stderr)
