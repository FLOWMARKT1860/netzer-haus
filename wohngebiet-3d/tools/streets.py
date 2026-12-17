"""Streets as they are built in Baden-Wuerttemberg, measured on the orthophoto.

Usage (in the work folder, after build_data.py): python3 streets.py <dir with dop20rgb_32_*_bw_*.tif>
Adds "streets" to data.json. build_data.py calls build() itself when the DOP folder is given in DOP_DIR.

For every road the photo is sampled in cross profiles every metre (DOP20, 0.2 m). A running median over
16 m of road removes cars and shadows; each median profile is read as: asphalt core, a light gutter or
edge line on each side (Pflasterrinne / Bord), then a paved side strip (Gehweg, Schrammbord with the lamps)
up to the gardens. Where no photo covers a road, the class gives the cross section.
"""
import sys, os, re, json, math, glob
import numpy as np
from PIL import Image
from pyproj import Transformer
import shapely
from shapely.geometry import shape, LineString, Point
from shapely.ops import linemerge

Image.MAX_IMAGE_PIXELS = None
LAT0, LON0 = 48.00198, 9.50019
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110574.0
H = 850.0
T = Transformer.from_crs('EPSG:4326', 'EPSG:25832', always_xy=True)
STEP, DO, OMAX = 1.0, 0.2, 14.0              # station spacing, sample spacing across, half profile (m)
OFFS = np.arange(-OMAX, OMAX + 1e-6, DO)
NO = len(OFFS)
CARS = ("primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "service", "unknown")
WALKS = ("footway", "path", "cycleway", "pedestrian", "steps", "track", "bridleway")
# the cross section the class gives where the photo cannot (asphalt core width, gutter, side strips)
DEFAULT = {"primary": (7.5, 0.0, 0.0), "secondary": (6.5, 0.0, 0.0), "tertiary": (6.0, 0.3, 1.5), "residential": (5.2, 0.35, 1.0),
           "unclassified": (5.0, 0.0, 0.0), "living_street": (4.5, 0.35, 0.0), "service": (3.2, 0.0, 0.0), "unknown": (3.5, 0.0, 0.0),
           "footway": (1.8, 0, 0), "path": (1.6, 0, 0), "cycleway": (2.2, 0, 0), "pedestrian": (4.0, 0, 0), "steps": (2.0, 0, 0),
           "track": (3.0, 0, 0), "bridleway": (2.0, 0, 0)}


def to_local(g):
    return shapely.transform(g, lambda c: np.column_stack(((c[:, 0] - LON0) * KX, (c[:, 1] - LAT0) * KY)))


def utm(x, north):
    return T.transform(LON0 + np.asarray(x) / KX, LAT0 + np.asarray(north) / KY)


class Photo:
    """bilinear RGB on the DOP20 tiles (nan outside)"""
    def __init__(self, folder):
        self.tiles, self.cache = {}, {}
        for f in glob.glob(os.path.join(folder, 'dop20rgb_32_*_*_1_bw_*.tif')):
            m = re.search(r'dop20rgb_32_(\d+)_(\d+)_1_bw', os.path.basename(f))
            self.tiles[(int(m.group(1)), int(m.group(2)))] = f

    def tile(self, k):
        if k not in self.cache:
            self.cache[k] = np.asarray(Image.open(self.tiles[k]).convert('RGB')) if k in self.tiles else None
        return self.cache[k]

    def sample(self, x, north):
        E, N = utm(np.ravel(x), np.ravel(north))
        out = np.full(E.shape + (3,), np.nan, np.float32)
        ke, kn = np.floor(E / 1000).astype(int), np.floor(N / 1000).astype(int)
        for e, n in set(zip(ke.tolist(), kn.tolist())):
            a = self.tile((e, n))
            if a is None: continue
            sel = (ke == e) & (kn == n)
            c = np.clip((E[sel] - e * 1000) / 0.2 - 0.5, 0, 4998.999); r = np.clip(((n + 1) * 1000 - N[sel]) / 0.2 - 0.5, 0, 4998.999)
            c0, r0 = c.astype(int), r.astype(int); dc, dr = (c - c0)[:, None], (r - r0)[:, None]
            out[sel] = (a[r0, c0] * (1 - dc) * (1 - dr) + a[r0, c0 + 1] * dc * (1 - dr) + a[r0 + 1, c0] * (1 - dc) * dr + a[r0 + 1, c0 + 1] * dc * dr)
        return out.reshape(np.shape(x) + (3,))


def load_roads(path):
    """Overture segments -> merged lines per (class, name), local metres (x east, y north)"""
    groups = {}
    for f in json.load(open(path))["features"]:
        p = f["properties"]
        if p.get("subtype") != "road": continue
        cls = p.get("class") or "unknown"
        if cls not in CARS and cls not in WALKS: continue
        g = to_local(shape(f["geometry"])).intersection(shapely.box(-H - 30, -H - 30, H + 30, H + 30))
        if g.is_empty: continue
        name = (p.get("names") or {}).get("primary") or ""
        groups.setdefault((cls, name), []).extend(g.geoms if hasattr(g, "geoms") else [g])
    roads = []
    for (cls, name), ls in groups.items():
        m = linemerge([l for l in ls if l.geom_type == "LineString"])
        for l in (m.geoms if hasattr(m, "geoms") else [m]):
            if l.length >= 3: roads.append({"cls": cls, "name": name, "line": l})
    return roads


def stations(line):
    """points every STEP along the line with a smoothed left normal"""
    L = line.length
    s = np.linspace(0, L, max(2, int(round(L / STEP)) + 1))
    P = np.array([line.interpolate(t).coords[0] for t in s])
    A = np.array([line.interpolate(max(0, t - 3)).coords[0] for t in s]); B = np.array([line.interpolate(min(L, t + 3)).coords[0] for t in s])
    d = B - A; d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
    return s, P, d, np.column_stack((-d[:, 1], d[:, 0]))


def features(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    v = (r + g + b) / 3
    sat = np.max(rgb, -1) - np.min(rgb, -1)
    gr = 2 * g - r - b
    return v, sat, gr


def read_profile(rgb):
    """one (median) cross profile -> [centre, core width, gutter L/R, side L/R, side brightness L/R, asphalt brightness,
    edge sure L/R] or None. left = positive offsets. An edge that ends in shadow is not sure."""
    v, sat, gr = features(rgb)
    ok = ~np.isnan(v)
    paved = ok & (sat < 30) & (gr < 9) & (v > 105)
    mid = np.abs(OFFS) < 2.6
    if (paved & mid).sum() < 8: return None
    ref = float(np.median(v[paved & mid]))
    core = paved & (np.abs(v - ref) < 11)
    shadow = ok & (v < ref - 25) & (sat < 40) & (gr < 12) & (rgb[..., 2] >= rgb[..., 0] - 6)
    cand = np.where(core & (np.abs(OFFS) < 3.0))[0]
    if not len(cand): return None
    c0 = cand[np.argmin(np.abs(OFFS[cand]))]
    marks = []
    def walk(step):
        k = last = c0
        while 0 <= k + step < NO:
            q = k + step
            if core[q]: k = last = q; continue
            if paved[q] and v[q] > ref + 9:          # a white line on the asphalt: more asphalt follows it
                r = q
                while 0 <= r < NO and paved[r] and v[r] > ref + 9 and abs(r - q) < 4: r += step
                run = [x for x in range(r, r + 8 * step, step) if 0 <= x < NO]
                if len(run) == 8 and core[run].all(): k = last = r; marks.append(0.5 * (OFFS[q] + OFFS[r - step])); continue
            if not shadow[q]: return last, True
            r = q                    # walk through a shadow, keep going if asphalt follows it
            while 0 <= r < NO and shadow[r] and abs(OFFS[r] - OFFS[last]) < 6: r += step
            if 0 <= r < NO and core[r]: k = last = r; continue
            return last, False
        return last, False
    (i0, sure0), (i1, sure1) = walk(-1), walk(1)
    ends, sure = (i0, i1), (sure0, sure1)
    i0, i1 = ends
    width = (i1 - i0 + 1) * DO
    if width < 1.0: return None
    out = [0.5 * (OFFS[i0] + OFFS[i1]), width]
    sides = []
    inside = lambda k: 0 <= k < NO
    for step, start in ((-1, i0 - 1), (1, i1 + 1)):
        k = start; gw = 0
        while inside(k) and paved[k] and v[k] > ref + 9 and gw < 6: k += step; gw += 1
        if gw * DO > 1.0:            # a wide light band right at the asphalt: a light sidewalk without gutter line
            k = start; gw = 0
        # side strip: paving whose brightness stays near its start (private paving behind it is lighter or darker)
        sw = 0; sv = []
        ks = [q for q in range(k, k + 4 * step, step) if inside(q) and paved[q]]
        v0 = float(np.median(v[ks])) if ks else 0.0
        while inside(k) and ok[k] and sat[k] < 36 and gr[k] < 9 and v[k] > 105 and abs(v[k] - v0) < 13 and sw < 25:
            sv.append(v[k]); k += step; sw += 1
        ew = 0                        # edging stone: one to two light samples
        while sw and inside(k) and paved[k] and v[k] > v0 + 9 and ew < 3: k += step; ew += 1
        if ew == 3: k -= 3 * step; ew = 0
        if not sure[0 if step < 0 else 1]: gw, sw, ew, sv = np.nan, np.nan, 0, []
        sides.append((gw * DO, (sw + ew) * DO, float(np.median(sv)) if sv else 0.0))
    (gR, sR, vR), (gL, sL, vL) = sides    # step -1 = towards negative offsets = right side
    return out + [gL, gR, sL, sR, vL, vR, ref, float(sure[1]), float(sure[0])]


def measure(roads, photo):
    """per road: station arrays of the fitted cross section"""
    for rd in roads:
        s, P, d, n = stations(rd["line"])
        rd.update(s=s, P=P, d=d, n=n)
        X = P[:, None, 0] + n[:, None, 0] * OFFS[None, :]; Y = P[:, None, 1] + n[:, None, 1] * OFFS[None, :]
        rgb = photo.sample(X, Y) if photo else np.full(X.shape + (3,), np.nan, np.float32)
        rd["rgb"] = rgb
        ns = len(s)
        prm = np.full((ns, 11), np.nan)
        half = 8
        for i in range(0, ns):
            w = rgb[max(0, i - half): i + half + 1]
            if np.isnan(w[:, NO // 2, 0]).mean() > 0.5: continue
            med = np.nanmedian(w, axis=0)
            r = read_profile(med)
            if r is not None: prm[i] = r
        rd["raw"] = prm
    return roads


def smooth_params(rd):
    """edges and strips filtered along the road; sure edges only; class defaults where the photo gives nothing.
    prm columns: centre, core width, gutter L, gutter R, side L, side R, side brightness L, R, asphalt brightness"""
    raw = rd["raw"]; ns = len(raw)
    cls = rd["cls"]
    core, gut, side = DEFAULT.get(cls, (4, 0, 0))
    lo, hi = (3.0, 9.5) if cls in CARS and cls != "service" else (1.0, 6.0)
    out = np.zeros((ns, 9))
    out[:] = [0, core, gut, gut, side, side, 0, 0, 0]
    rd["measured"] = False
    good = ~np.isnan(raw[:, 0]) & (raw[:, 1] >= lo) & (raw[:, 1] <= hi + 2)
    if good.sum() < max(3, 0.25 * ns):
        rd["prm"] = out; return rd
    I = np.arange(ns)
    def fill(col, ok, q=None, win=10):
        idx = np.where(ok)[0]
        if not len(idx): return None
        f = np.interp(I, idx, col[idx])
        return np.array([np.percentile(f[max(0, i - win): i + win + 1], q) if q is not None else np.median(f[max(0, i - win): i + win + 1]) for i in I])
    eL = raw[:, 0] + raw[:, 1] / 2; eR = raw[:, 0] - raw[:, 1] / 2
    sL = good & (raw[:, 9] > 0.5); sR = good & (raw[:, 10] > 0.5)
    EL, ER = fill(eL, sL), fill(eR, sR)
    if EL is None and ER is None: rd["prm"] = out; return rd
    Wm = float(np.median(raw[good, 1][(raw[good, 9] > 0.5) & (raw[good, 10] > 0.5)])) if ((raw[good, 9] > 0.5) & (raw[good, 10] > 0.5)).any() else core
    if EL is None: EL = ER + max(Wm, core)
    if ER is None: ER = EL - max(Wm, core)
    W = np.clip(EL - ER, lo, hi)
    out[:, 0] = (EL + ER) / 2; out[:, 1] = W
    for c, okc in ((2, sL), (3, sR), (6, sL), (7, sR), (8, good)):
        r = fill(raw[:, c], okc & ~np.isnan(raw[:, c]))
        if r is not None: out[:, c] = r
    for c, okc in ((4, sL), (5, sR)):   # side strips: drives and paved yards only ever widen them: a low quantile over 25 m
        r = fill(raw[:, c], okc & ~np.isnan(raw[:, c]), q=30, win=12)
        if r is not None: out[:, c] = r
    rd["measured"] = True
    rd["prm"] = out
    return rd


def driveways(rd):
    """per station and side: does paving go on behind the side strip (a drive, a paved yard)?"""
    rgb = rd.get("rgb"); prm = rd["prm"]; ns = len(prm)
    drive = np.zeros((ns, 2), bool)
    if rgb is None or not rd["measured"]: rd["drive"] = drive; return rd
    v, sat, gr = features(rgb)
    paved = (~np.isnan(v)) & (sat < 36) & (gr < 9) & (v > 105)
    c, W, gL, gR, sL, sR = (prm[:, j] for j in range(6))
    for side, (edge) in enumerate((c + W / 2 + gL + sL, -(c - W / 2 - gR - sR))):
        sign = 1 if side == 0 else -1
        for i in range(ns):
            o = np.arange(edge[i] + 0.3, edge[i] + 2.3, DO) * sign
            k = np.clip(np.round((o + OMAX) / DO).astype(int), 0, NO - 1)
            drive[i, side] = paved[i, k].mean() >= 0.7
    # runs shorter than 2.5 m are noise, gaps under 1.5 m are joined
    for side in range(2):
        d = drive[:, side]
        for val, minlen in ((False, 2), (True, 3)):
            i = 0
            while i < ns:
                j = i
                while j < ns and d[j] == d[i]: j += 1
                if d[i] == val and j - i < minlen and i > 0 and j < ns: d[i:j] = not val
                i = j
    rd["drive"] = drive
    return rd


# ---------------------------------------------------------------- layout
MAIN = ("primary", "secondary", "tertiary")
RES = ("residential", "unclassified", "living_street", "unknown")
GUT = (0.3, 0.5)          # gutter (Pflasterrinne, 2-3 rows of concrete setts)
CURB = 0.15               # curb top width (Hoch-/Tiefbord)
RAISE = 0.12              # curb reveal at a sidewalk (Hochbord, Anschlag 12 cm)
FILLET = 4.0              # corner radius at junctions (Eckausrundung)


def in_new_quarter(x, z):
    """the new quarter (built from about 2015 on), same box as in build_data.py and index.html"""
    return (-130 < x) & (x < 210) & (-80 < z) & (z < 130) | (-130 < x) & (x < 60) & (-160 < z) & (z <= -80)


def ribbon(P, n, a, b):
    """polygon between the offset curves a and b (arrays) of a station line"""
    if len(P) < 2: return None
    L = P + n * a[:, None]; R = P + n * b[:, None]
    pg = shapely.Polygon(np.vstack((L, R[::-1])))
    return pg if pg.is_valid else pg.buffer(0)


def runs(mask):
    i, n = 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]: j += 1
            yield i, j
            i = j + 1
        else:
            i += 1


def polys_of(g, min_area=0.3):
    if g is None or g.is_empty: return []
    gs = g.geoms if hasattr(g, "geoms") else [g]
    return [p for p in gs if p.geom_type == "Polygon" and p.area >= min_area]


def densify(coords, step=1.0):
    out = []
    for p, q in zip(coords[:-1], coords[1:]):
        k = max(1, int(math.ceil(math.hypot(q[0] - p[0], q[1] - p[1]) / step)))
        for t in range(k): out.append((p[0] + (q[0] - p[0]) * t / k, p[1] + (q[1] - p[1]) * t / k))
    return np.array(out)


def thin(xy, attr, tol=0.03, tolv=None):
    """drop ring vertices that lie on the line between their neighbours and carry the same attributes
    (numbers within tolv: brightness may wander a little)"""
    tolv = np.zeros(attr.shape[1], int) if tolv is None else np.asarray(tolv)
    keep = np.ones(len(xy), bool)
    changed = True
    while changed:
        changed = False
        idx = np.where(keep)[0]
        if len(idx) < 8: break
        for k in range(1, len(idx) - 1, 2):
            i, j, l = idx[k - 1], idx[k], idx[k + 1]
            if (np.abs(attr[i].astype(int) - attr[j]) > tolv).any() or (np.abs(attr[l].astype(int) - attr[j]) > tolv).any(): continue
            p, q, r = xy[i], xy[j], xy[l]
            d = q - p; e = r - p
            den = math.hypot(*e)
            if den < 1e-6: continue
            if abs(d[0] * e[1] - d[1] * e[0]) / den < tol and den < 60:
                keep[j] = False; changed = True
    return keep


TILE, SEAM = 25.0, 9


def tiles(g):
    """the polygons of g cut along the 25 m grid (aligned with the terrain grid)"""
    out = []
    for p in polys_of(g):
        x0, y0, x1, y1 = p.bounds
        for x in np.arange(math.floor(x0 / TILE) * TILE, x1, TILE):
            for y in np.arange(math.floor(y0 / TILE) * TILE, y1, TILE):
                q = p.intersection(shapely.box(x, y, x + TILE, y + TILE))
                out += [r for r in polys_of(q, 0.05)]
    return out


class Pack:
    """rings as int16: [n, x0 dm, z0 dm, then n-1 deltas in cm (x, z)], attributes as uint8 per vertex"""
    def __init__(self, nattr, tolv=None):
        self.i16, self.u8, self.nattr, self.npoly, self.tolv = [], [], nattr, 0, tolv

    def add(self, pg, attrs_fn, extra=(), seam=None):
        """seam = (column, value): edges along a tile line get that attribute (no curb, no edging there)"""
        rings = [pg.exterior] + list(pg.interiors)
        rings = [r for r in rings if len(r.coords) >= 4]
        if not rings: return
        self.i16 += [len(rings)] + list(extra); self.npoly += 1
        for k, r in enumerate(rings):
            c = np.array(r.coords)[:-1]
            if k == 0 and not r.is_ccw: c = c[::-1]
            if k > 0 and r.is_ccw: c = c[::-1]
            xy = densify(np.vstack((c, c[:1])), 1.0)
            at = attrs_fn(xy).astype(np.int64)
            if seam is not None:
                on = lambda v: np.abs(v / TILE - np.round(v / TILE)) * TILE < 1e-5
                nx, ny = np.roll(xy, -1, axis=0).T
                s = (on(xy[:, 0]) & on(nx) & (np.abs(xy[:, 0] - nx) < 1e-5)) | (on(xy[:, 1]) & on(ny) & (np.abs(xy[:, 1] - ny) < 1e-5))
                at[s, seam[0]] = seam[1]
            at = at.astype(np.uint8)
            keep = thin(xy, at, tolv=self.tolv)
            xy, at = xy[keep], at[keep]
            # local frame: x east, z south, centimetres
            X = np.round(xy[:, 0] * 100).astype(np.int64); Z = np.round(-xy[:, 1] * 100).astype(np.int64)
            x0, z0 = int(round(X[0] / 10)), int(round(Z[0] / 10))
            X[0], Z[0] = x0 * 10, z0 * 10
            dx, dz = np.diff(X), np.diff(Z)
            if np.abs(dx).max(initial=0) > 32000 or np.abs(dz).max(initial=0) > 32000: raise ValueError("ring step too long")
            self.i16 += [len(X), x0, z0] + np.column_stack((dx, dz)).ravel().tolist()
            self.u8 += at.reshape(-1, self.nattr).ravel().tolist()

    def out(self):
        import base64
        return {"n": self.npoly, "i": base64.b64encode(np.array(self.i16, dtype="<i2").tobytes()).decode(),
                "a": base64.b64encode(np.array(self.u8, dtype=np.uint8).tobytes()).decode()}


def build(roads, bld_polys, lamps_osm=()):
    """the street layout: polygons, curbs, markings and furniture (see index.html for the format)"""
    from scipy.spatial import cKDTree
    cars = [r for r in roads if r["cls"] in CARS]
    walks = [r for r in roads if r["cls"] in WALKS]
    bc = np.array([p.centroid.coords[0] for p in bld_polys]) if bld_polys else np.zeros((0, 2))
    btree = cKDTree(bc) if len(bc) else None
    bunion = shapely.unary_union([p.buffer(0.05) for p in bld_polys]) if bld_polys else shapely.Polygon()
    shapely.prepare(bunion)
    # ---- cross section per station and side
    for rd in roads:
        P, n, prm = rd["P"], rd["n"], rd["prm"]
        cls = rd["cls"]; ns = len(P)
        c, W = prm[:, 0], prm[:, 1]
        town = (btree.query_ball_point(P, 50, return_length=True) >= 3) if btree else np.zeros(ns, bool)
        newq = in_new_quarter(P[:, 0], -P[:, 1])
        rd["town"], rd["newq"] = town, newq
        g = np.zeros((ns, 2)); s = np.zeros((ns, 2)); code = np.zeros((ns, 2), int); vs = np.zeros((ns, 2))
        for k, (gc, sc, vc) in enumerate(((2, 4, 6), (3, 5, 7))):
            gm, sm = prm[:, gc], prm[:, sc]
            if cls in WALKS or cls == "service":
                continue
            if rd["measured"]:
                gg = np.where(gm >= 0.2, np.clip(gm, *GUT), 0.0)
                ss = np.where(sm >= 0.6, np.minimum(sm, 3.5), 0.0)
            else:
                gg = np.full(ns, 0.35)
                ss = np.full(ns, (2.0 if cls in MAIN else 1.5) if (k == 1 or cls in MAIN) else 0.0)
            rural = ~town
            if cls in MAIN:                       # out of town: no gutter, no curb, the white edge line instead
                gg = np.where(rural, 0.0, np.maximum(gg, 0.3)); ss = np.where(rural, 0.0, ss)
            else:
                gg = np.where(rural & (ss == 0), 0.0, gg)
            raised = (ss >= 1.3) & town & ~newq
            for a, b in runs(raised):
                if b - a < 10: raised[a:b + 1] = False
            gg = np.where(raised, np.maximum(gg, 0.3), gg)
            cd = np.where(raised, 2, np.where(town & ((gg > 0) | (ss > 0) | (cls in RES)), 1, 0))
            cd = np.where(raised & rd["drive"][:, k], 3, cd)
            g[:, k], s[:, k], code[:, k] = gg, ss, cd
            vs[:, k] = np.where(prm[:, vc] > 0, prm[:, vc], 200)
        if cls in MAIN:
            # rural roads: the measured core stops at the white edge lines; the asphalt goes on a little behind them
            ext = np.where(rd["town"], 0.0, 0.35)
            W = W + 2 * ext
        rd["g"], rd["s"], rd["code"], rd["vs"] = g, s, code, vs
        rd["eL"] = c + W / 2 + g[:, 0]; rd["eR"] = c - W / 2 - g[:, 1]
        rd["W"] = W
    # ---- carriageway
    ends = []
    for rd in cars:
        for i in (0, len(rd["P"]) - 1):
            ends.append((rd["P"][i], rd))
    lines = [rd["line"] for rd in cars]
    ltree = shapely.STRtree(lines)
    junctions = []
    for p, rd in ends:
        pt = shapely.Point(p)
        near = [lines[j] for j in ltree.query(pt.buffer(1.5)) if lines[j] is not rd["line"]]
        if any(l.distance(pt) < 1.5 for l in near): junctions.append(p)
    J = shapely.unary_union([shapely.Point(p).buffer(14) for p in junctions]) if junctions else shapely.Polygon()
    pieces = []
    for rd in cars:
        P, n = rd["P"], rd["n"]
        rb = ribbon(P, n, rd["eL"], rd["eR"])
        if rb is not None: pieces.append(rb)
        for i in (0, len(P) - 1):     # round caps: the joints of bends and the ends of dead ends
            r = 0.5 * (rd["eL"][i] - rd["eR"][i]); m = P[i] + n[i] * 0.5 * (rd["eL"][i] + rd["eR"][i])
            pieces.append(shapely.Point(m).buffer(r, quad_segs=10))
    A = shapely.unary_union(pieces)
    Ac = A.buffer(FILLET, quad_segs=8).buffer(-FILLET, quad_segs=8)
    A = shapely.unary_union([A, Ac.intersection(J)])
    A = A.buffer(-0.4, quad_segs=4).buffer(0.4, quad_segs=4).simplify(0.02)
    A = shapely.unary_union(polys_of(A.intersection(shapely.box(-H + 1, -H + 1, H - 1, H - 1)), 2.0))
    # samples of the cross section along both outer edges, to give each ring vertex its gutter, curb and colour
    pts, att = [], []
    for rd in cars:
        P, n = rd["P"], rd["n"]
        for k, e in ((0, rd["eL"]), (1, rd["eR"])):
            pts.append(P + n * e[:, None])
            # outside the photo: the typical brightness measured on it (main roads a little darker)
            br = np.where(rd["prm"][:, 8] > 0, rd["prm"][:, 8], 170 if rd["cls"] in MAIN else 178)
            bs = np.where(rd["vs"][:, k] > 0, rd["vs"][:, k], 200)
            att.append(np.column_stack((np.round(rd["g"][:, k] * 100), rd["code"][:, k], np.clip(br, 120, 235), np.clip(bs, 120, 235))))
    pts = np.vstack(pts); att = np.vstack(att).astype(int)
    etree = cKDTree(pts)

    def a_attr(xy):
        d, i = etree.query(xy)
        return att[i]
    # ---- side strips (sidewalks raised behind a Hochbord, flush strips elsewhere)
    Sr, Sf = [], []
    for rd in cars:
        P, n = rd["P"], rd["n"]
        for k, sign in ((0, 1), (1, -1)):
            s, cd = rd["s"][:, k], rd["code"][:, k]
            e = rd["eL"] if k == 0 else rd["eR"]
            for i, j in runs(s > 0):
                if j - i < 2: continue
                for raised in (True, False):
                    m = ((cd[i:j + 1] >= 2) == raised)
                    for a, b in runs(m):
                        a += i; b += i
                        if b - a < 2: continue
                        sl = slice(max(i, a - 1), min(j, b + 1) + 1)
                        rb = ribbon(P[sl], n[sl], e[sl], e[sl] + sign * s[sl])
                        if rb is not None: (Sr if raised else Sf).append(rb)
    A15 = A.buffer(CURB, quad_segs=6)
    Sr = shapely.unary_union(Sr) if Sr else shapely.Polygon()
    Sf = shapely.unary_union(Sf) if Sf else shapely.Polygon()
    Sf = Sf.difference(Sr)
    clean = lambda g: shapely.unary_union(polys_of(g.difference(A15).difference(bunion).buffer(-0.12, quad_segs=3).buffer(0.12, quad_segs=3).simplify(0.02), 0.6))
    Sr, Sf = clean(Sr), clean(Sf)
    A15b = A15.boundary
    shapely.prepare(A15)

    def s_attr(xy):
        d, i = etree.query(xy)
        outer = shapely.distance(A15b, shapely.points(xy)) > 0.05
        return np.column_stack((outer.astype(int), att[i][:, 3]))
    # ---- footways, paths, tracks
    Wg = {0: [], 1: [], 2: []}      # 0 pavers, 1 asphalt, 2 gravel
    for rd in walks:
        P, n, prm = rd["P"], rd["n"], rd["prm"]
        c, W = prm[:, 0], np.clip(prm[:, 1], 1.0, 4.5 if rd["cls"] != "track" else 3.6)
        ref = float(np.median(prm[:, 8])) if rd["measured"] else 0
        rgb = rd.get("rgbcore")
        cls = rd["cls"]
        if cls in ("track", "path", "bridleway"): kind = 1 if rd["measured"] and ref < 196 else 2
        elif cls == "cycleway": kind = 1
        else: kind = 0
        rd["kind"] = kind
        rb = ribbon(P, n, c + W / 2, c - W / 2)
        if rb is not None: Wg[kind].append(rb)
    taken = shapely.unary_union([A15, Sr, Sf])
    Wp = {}
    for kind in Wg:
        g = shapely.unary_union(Wg[kind]) if Wg[kind] else shapely.Polygon()
        for k2 in range(kind): g = g.difference(Wp[k2])
        Wp[kind] = shapely.unary_union(polys_of(g.difference(taken).difference(bunion).simplify(0.03), 1.0))
    # ---- pack, cut into tiles of 25 m (short triangles in the browser; tile edges are marked as seams)
    pa = Pack(4, tolv=(0, 0, 12, 12))
    for pg in tiles(A): pa.add(pg, a_attr, seam=(1, SEAM))
    ps = Pack(2, tolv=(0, 12))
    for raised, S in ((1, Sr), (0, Sf)):
        for pg in tiles(S): ps.add(pg, s_attr, extra=(raised,), seam=(0, SEAM))
    pw = Pack(1)
    for kind in Wp:
        for pg in tiles(Wp[kind]): pw.add(pg, lambda xy: np.ones((len(xy), 1), int), extra=(kind,), seam=(0, SEAM))
    out = {"A": pa.out(), "S": ps.out(), "W": pw.out()}
    out.update(furniture(cars, A, Sr, Sf, junctions, bunion, lamps_osm))
    print("streets:", {k: (out[k]["n"], (len(out[k]["i"]) + len(out[k]["a"])) // 1024) for k in "ASW"}, "(polygons, KB),",
          len(junctions), "junction ends", file=sys.stderr)
    return out


def furniture(cars, A, Sr, Sf, junctions, bunion, lamps_osm):
    """markings, manhole covers, gullies, lamps, signs, delineator posts.
    Angles are atan2(north, east) of the object's local x axis (three.js rotation.y)."""
    rng = np.random.default_rng(1860)
    jt = np.array(junctions) if junctions else np.zeros((0, 2))
    from scipy.spatial import cKDTree
    jtree = cKDTree(jt) if len(jt) else None
    near_j = lambda p, r: jtree is not None and len(jtree.query_ball_point(p, r)) > 0
    r1 = lambda v: round(float(v), 2)
    loc = lambda p: [r1(p[0]), r1(-p[1])]
    marks, holes, gullies, lamps, posts, signs, names = [], [], [], [], [], [], []
    Sall = shapely.unary_union([Sr, Sf])
    shapely.prepare(A); shapely.prepare(Sall)
    lamp_pts = [tuple(p) for p in lamps_osm]
    for rd in cars:
        P, n, d, cls = rd["P"], rd["n"], rd["d"], rd["cls"]
        ns = len(P)
        if ns < 3: continue
        c = rd["prm"][:, 0]; W = rd["W"]
        town = rd["town"]
        mid = P + n * c[:, None]
        # markings: a broken centre line on the main roads (3 m line, 6 m gap in town, 6/12 outside), white edge lines outside
        if cls in MAIN:
            ok = np.array([not near_j(p, 12) for p in mid])
            for i, j in runs(ok):
                if j - i < 6: continue
                seg = mid[i:j + 1]
                marks.append({"t": 0 if town[(i + j) // 2] else 1, "p": [v for p in seg[::2] for v in loc(p)] + loc(seg[-1])})
                if not town[(i + j) // 2]:
                    for sgn in (1, -1):
                        e = P[i:j + 1] + n[i:j + 1] * (c[i:j + 1] + sgn * (W[i:j + 1] / 2 - 0.35 - 0.06))[:, None]
                        marks.append({"t": 2, "p": [v for p in e[::2] for v in loc(p)] + loc(e[-1])})
        if cls not in MAIN and cls not in RES: continue
        # manhole covers about every 45 m (two side by side in the new quarter: foul and rain water sewers)
        for i in range(int(rng.uniform(8, 20)), ns - 5, 45):
            if near_j(mid[i], 9) or not town[i]: continue
            if rd["newq"][i]:
                for off, dj in ((-0.9, 0), (0.9, 2)):
                    k = min(ns - 1, i + dj); holes.append(loc(P[k] + n[k] * (c[k] + off)) + [0])
            else:
                holes.append(loc(mid[i] + n[i] * rng.uniform(-0.4, 0.4)) + [1])
        # gullies (Strassenablauf 500x500) in the gutter about every 30 m, staggered
        for k, sgn in ((0, 1), (1, -1)):
            e = rd["eL"] if k == 0 else rd["eR"]
            g = rd["g"][:, k]
            for i in range(int(15 + 15 * k + rng.uniform(-4, 4)), ns - 3, 30):
                if near_j(P[i], 8) or not town[i] or rd["code"][i, k] == 0 and g[i] == 0: continue
                off = e[i] - sgn * (g[i] / 2 if g[i] > 0 else 0.3)
                p = P[i] + n[i] * off
                gullies.append(loc(p) + [r1(math.atan2(d[i][1], d[i][0]))])
        # street lamps every ~32 m, on the side strip (the strip with the lamps in the new quarter)
        if town.mean() > 0.5 and cls in RES:
            s = rd["s"]
            side = 0 if (s[:, 0] > 0.5).mean() >= (s[:, 1] > 0.5).mean() else 1
            sgn = 1 if side == 0 else -1
            e = rd["eL"] if side == 0 else rd["eR"]
            for i in range(int(rng.uniform(6, 16)), ns - 4, 32):
                if not town[i]: continue
                w = s[i, side]
                off = e[i] + sgn * (CURB + (min(0.5, (w - CURB) / 2) if w > 0.5 else 0.45))
                p = P[i] + n[i] * off
                if any(math.hypot(p[0] - q[0], p[1] - q[1]) < 14 for q in lamp_pts): continue
                if bunion.contains(shapely.Point(p)) or A.contains(shapely.Point(p)): continue
                lamp_pts.append(tuple(p))
                lamps.append(loc(p) + [r1(math.atan2(-sgn * n[i][1], -sgn * n[i][0]))])
        # delineator posts (Leitpfosten) every 50 m along roads out of town
        if cls in MAIN or cls == "unclassified":
            for i in range(10, ns - 3, 50):
                if town[i] or near_j(P[i], 15): continue
                for k, sgn in ((0, 1), (1, -1)):
                    e = rd["eL"] if k == 0 else rd["eR"]
                    p = P[i] + n[i] * (e[i] + sgn * 0.75)
                    posts.append(loc(p) + [r1(math.atan2(d[i][1], d[i][0])), k])
    # signs at junctions: street names (Zeichen 437), zone 30 entries (274.1), give way (205) with a Wartelinie, dead ends (357)
    name_idx = {}
    def nid(nm):
        if nm not in name_idx: name_idx[nm] = len(names); names.append(nm)
        return name_idx[nm]
    def put_sign(p, ang, kind, extra=()):
        pt = shapely.Point(p)
        if abs(p[0]) > H - 5 or abs(p[1]) > H - 5 or A.contains(pt) or bunion.contains(pt): return False
        signs.append(loc(p) + [r1(ang), kind] + list(extra)); return True
    by_end = []
    for rd in cars:
        for end in (0, -1):
            P = rd["P"]
            if len(P) < 6: continue
            p = P[end]
            if not near_j(p, 1.6): continue
            din = rd["d"][end] * (1 if end == 0 else -1)      # pointing from the junction into the road
            by_end.append((p, din, rd, end))
    used = []
    for p, din, rd, end in by_end:
        if not rd["town"][end] and rd["cls"] not in RES: continue
        right = np.array([din[1], -din[0]])                   # right hand side when driving into the road
        # the road it joins
        others = [o for q, dd, o, e2 in by_end if o is not rd and math.hypot(*(q - p)) < 2.0]
        cross = [o for o in cars if o is not rd and o["line"].distance(shapely.Point(p)) < 1.6]
        main = max(cross, key=lambda o: (bool(o["name"]) and o["name"] != rd["name"], o["cls"] in MAIN, float(np.median(o["W"]))), default=None)
        hw = (float(np.median(main["W"])) / 2 + 0.4) if main is not None else 3.0
        hm = float(max(rd["eL"][end], -rd["eR"][end]))
        k = 0 if end == 0 else len(rd["P"]) - 1
        # the street name sign on the corner to the right of the road's mouth
        q = p + din * (hw + 1.2) + right * (hm + 0.9)
        if rd["name"] and main is not None and all(math.hypot(*(np.array(u) - q)) > 8 for u in used):
            ang = math.atan2(din[1], din[0])
            nm2 = main["name"] if main["name"] and main["name"] != rd["name"] else ""
            if nm2:
                # the other street's plate is turned along that street
                md = main["d"][np.argmin(np.hypot(*(main["P"] - p).T))]
                if put_sign(q, ang, 0, [nid(rd["name"]), r1(math.atan2(md[1], md[0])), nid(nm2)]): used.append(q)
            elif put_sign(q, ang, 0, [nid(rd["name"]), 0, -1]): used.append(q)
        if main is not None and main["cls"] in MAIN and rd["cls"] in RES and rd["town"][k]:
            # driving in: Tempo-30-Zone on the right; driving out: give way, with the broken Wartelinie
            put_sign(p + din * (hw + 6) + right * (hm + 0.8), math.atan2(-din[1], -din[0]), 1)
            put_sign(p + din * (hw + 1.5) - right * (hm + 0.8), math.atan2(din[1], din[0]), 2)
            w0 = p + din * (hw + 0.4)
            a, b = w0 - right * (hm - 0.3), w0 - right * 0.1   # the lane leaving the zone (right hand side when driving out)
            marks.append({"t": 3, "p": loc(a) + loc(b)})
    # dead ends: Sackgasse at the mouth of residential roads that end nowhere
    for rd in cars:
        if rd["cls"] not in RES or len(rd["P"]) < 20 or rd["line"].length < 40: continue
        P = rd["P"]
        e0, e1 = near_j(P[0], 1.6), near_j(P[-1], 1.6)
        if e0 == e1 or np.abs(P[-1 if e0 else 0]).max() > H - 25: continue
        end = 0 if e0 else -1
        din = rd["d"][end] * (1 if end == 0 else -1); right = np.array([din[1], -din[0]])
        hm = float(max(rd["eL"][end], -rd["eR"][end]))
        put_sign(P[end] + din * 10 + right * (hm + 0.8), math.atan2(-din[1], -din[0]), 3)
    inside = lambda q: abs(q[0]) < H - 3 and abs(q[1]) < H - 3
    holes, gullies, lamps, posts = ([q for q in L if inside(q)] for L in (holes, gullies, lamps, posts))
    for m in marks:
        p = m["p"]
        k = [i for i in range(0, len(p), 2) if inside(p[i:i + 2])]
        m["p"] = [p[i + j] for i in k for j in (0, 1)]
    marks = [m for m in marks if len(m["p"]) >= 4]
    print("furniture:", len(marks), "marks,", len(holes), "manholes,", len(gullies), "gullies,", len(lamps), "lamps,",
          len(posts), "posts,", len(signs), "signs", file=sys.stderr)
    return {"marks": marks, "holes": holes, "gullies": gullies, "lamps": lamps, "posts": posts, "signs": signs, "names": names}


def buildings_local(path):
    out = []
    for f in json.load(open(path))["features"]:
        g = to_local(shape(f["geometry"]))
        for p in (g.geoms if hasattr(g, "geoms") else [g]):
            if p.geom_type == "Polygon" and abs(p.centroid.x) < H + 50 and abs(p.centroid.y) < H + 50: out.append(p)
    return out


def run(dop_dir, data):
    photo = Photo(dop_dir) if dop_dir else None
    roads = load_roads("segments.geojson")
    measure(roads, photo)
    for rd in roads: smooth_params(rd); driveways(rd)
    bl = buildings_local("buildings.geojson")
    L = data.get("lamps", [])
    lamps = [(L[i], -L[i + 2]) for i in range(0, len(L), 3)]
    return build(roads, bl, lamps)


if __name__ == "__main__":
    data = json.load(open("data.json"))
    data["streets"] = run(sys.argv[1] if len(sys.argv) > 1 else None, data)
    json.dump(data, open("data.json", "w"), separators=(",", ":"), ensure_ascii=False)
    print("data.json", os.path.getsize("data.json") // 1024, "KB", file=sys.stderr)
