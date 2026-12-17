"""Turn fetched Overture GeoJSON + terrain tiles into a compact scene file (local metres)."""
import json, math, os, base64, random, hashlib
import numpy as np
import requests
from PIL import Image
import shapely
from shapely.geometry import shape, Point, LineString, Polygon, box, mapping
from shapely.strtree import STRtree

LAT0, LON0 = 48.00198, 9.50019          # the point the user gave
H = 850.0                               # half size of the detailed square (m)
OUT = 3000.0                            # half size of the schematic surroundings (m)
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110574.0

def to_local(g):
    # x = east, y = north (z in three.js is -north)
    return shapely.transform(g, lambda c: np.column_stack(((c[:, 0] - LON0) * KX, (c[:, 1] - LAT0) * KY)))

def load(name):
    out = []
    for f in json.load(open(f"{name}.geojson"))["features"]:
        g = to_local(shape(f["geometry"]))
        out.append((g, f["properties"]))
    return out

SQUARE = box(-H, -H, H, H)
r1 = lambda v: round(float(v), 1)

# ---------------- terrain ----------------
Z = 14
def tile_xy(lon, lat):
    n = 2 ** Z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n

def local_to_ll(x, y):
    return LON0 + x / KX, LAT0 + y / KY

os.makedirs("tiles14", exist_ok=True)
lo_a, la_a = local_to_ll(-OUT - 200, -OUT - 200); lo_b, la_b = local_to_ll(OUT + 200, OUT + 200)
tx0, ty1 = tile_xy(lo_a, la_a); tx1, ty0 = tile_xy(lo_b, la_b)
TX = range(int(tx0), int(tx1) + 1); TY = range(int(ty0), int(ty1) + 1)
mosaic = np.zeros((len(TY) * 256, len(TX) * 256), dtype=np.float64)
for i, ty in enumerate(TY):
    for j, tx in enumerate(TX):
        p = f"tiles14/{tx}_{ty}.png"
        if not os.path.exists(p):
            r = requests.get(f"https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{Z}/{tx}/{ty}.png", timeout=60)
            r.raise_for_status(); open(p, "wb").write(r.content)
        a = np.asarray(Image.open(p).convert("RGB")).astype(np.float64)
        mosaic[i*256:(i+1)*256, j*256:(j+1)*256] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
# light smoothing against SRTM noise
k = np.array([1, 4, 6, 4, 1], float); k /= k.sum()
mosaic = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, mosaic)
mosaic = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 0, mosaic)

def elev(x, y):
    lon, lat = local_to_ll(x, y)
    fx, fy = tile_xy(lon, lat)
    px = (fx - TX[0]) * 256 - 0.5; py = (fy - TY[0]) * 256 - 0.5
    x0 = int(math.floor(px)); y0 = int(math.floor(py)); dx = px - x0; dy = py - y0
    m = mosaic
    return (m[y0, x0] * (1-dx) * (1-dy) + m[y0, x0+1] * dx * (1-dy) +
            m[y0+1, x0] * (1-dx) * dy + m[y0+1, x0+1] * dx * dy)

# coarse far ring up to the horizon (z12 tiles, ~25 m pixels)
FAR, STEP_FAR = 8000.0, 200.0
def far_sampler():
    z = 12; n = 2 ** z
    txy = lambda lon, lat: ((lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    a = local_to_ll(-FAR - 600, -FAR - 600); b = local_to_ll(FAR + 600, FAR + 600)
    x0, y1 = txy(*a); x1, y0 = txy(*b)
    xs = range(int(x0), int(x1) + 1); ys = range(int(y0), int(y1) + 1)
    os.makedirs("tiles12", exist_ok=True)
    mos = np.zeros((len(ys) * 256, len(xs) * 256))
    for i, ty in enumerate(ys):
        for j, tx in enumerate(xs):
            pth = f"tiles12/{tx}_{ty}.png"
            if not os.path.exists(pth):
                r = requests.get(f"https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{tx}/{ty}.png", timeout=60)
                r.raise_for_status(); open(pth, "wb").write(r.content)
            im = np.asarray(Image.open(pth).convert("RGB")).astype(np.float64)
            mos[i*256:(i+1)*256, j*256:(j+1)*256] = im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768
    def f(x, y):
        fx, fy = txy(*local_to_ll(x, y))
        px = (fx - xs[0]) * 256 - 0.5; py = (fy - ys[0]) * 256 - 0.5
        xi, yi = int(px), int(py); dx, dy = px - xi, py - yi
        return (mos[yi, xi] * (1-dx) * (1-dy) + mos[yi, xi+1] * dx * (1-dy) + mos[yi+1, xi] * (1-dx) * dy + mos[yi+1, xi+1] * dx * dy)
    return f
elev_far = far_sampler()

STEP_IN, STEP_OUT = 10.0, 50.0
n_in = int(2 * H / STEP_IN) + 1
n_out = int(2 * OUT / STEP_OUT) + 1
base_elev = elev(0, 0)
inner = np.zeros((n_in, n_in)); outer = np.zeros((n_out, n_out))
for r in range(n_in):           # row 0 = north
    for c in range(n_in):
        inner[r, c] = elev(-H + c * STEP_IN, H - r * STEP_IN)
for r in range(n_out):
    for c in range(n_out):
        outer[r, c] = elev(-OUT + c * STEP_OUT, OUT - r * STEP_OUT)
# make inner borders match the coarse outer grid (linear between 50 m vertices)
ratio = int(STEP_OUT / STEP_IN)
def fix_edge(vals):
    v = vals.copy()
    for i in range(0, len(v) - 1, ratio):
        a, b = v[i], v[i + ratio]
        for t in range(1, ratio):
            v[i + t] = a + (b - a) * t / ratio
    return v
inner[0, :] = fix_edge(inner[0, :]); inner[-1, :] = fix_edge(inner[-1, :])
inner[:, 0] = fix_edge(inner[:, 0]); inner[:, -1] = fix_edge(inner[:, -1])
n_far = int(2 * FAR / STEP_FAR) + 1
far = np.zeros((n_far, n_far))
for r in range(n_far):
    for c in range(n_far):
        far[r, c] = elev_far(-FAR + c * STEP_FAR, FAR - r * STEP_FAR)
# outer border must match the far grid (linear between 200 m vertices)
rf = int(STEP_FAR / STEP_OUT)
def fix_edge_far(vals, far_vals):
    v = vals.copy()
    for i in range(0, len(v), rf):
        v[i] = far_vals[i // rf]
    for i in range(0, len(v) - 1, rf):
        a, b = v[i], v[i + rf]
        for t in range(1, rf):
            v[i + t] = a + (b - a) * t / rf
    return v
o0 = int((FAR - OUT) / STEP_FAR); o1 = int((FAR + OUT) / STEP_FAR)
outer[0, :] = fix_edge_far(outer[0, :], far[o0, o0:o1 + 1]); outer[-1, :] = fix_edge_far(outer[-1, :], far[o1, o0:o1 + 1])
outer[:, 0] = fix_edge_far(outer[:, 0], far[o0:o1 + 1, o0]); outer[:, -1] = fix_edge_far(outer[:, -1], far[o0:o1 + 1, o1])
inner -= base_elev; outer -= base_elev; far -= base_elev
print("relief inner", inner.min(), inner.max(), "outer", outer.min(), outer.max(), "far", far.min(), far.max())

def ground(x, y):
    """Bilinear on the inner grid (what the browser renders)."""
    c = (x + H) / STEP_IN; r = (H - y) / STEP_IN
    c = min(max(c, 0), n_in - 1.001); r = min(max(r, 0), n_in - 1.001)
    c0, r0 = int(c), int(r); dc, dr = c - c0, r - r0
    g = inner
    return (g[r0, c0] * (1-dc) * (1-dr) + g[r0, c0+1] * dc * (1-dr) + g[r0+1, c0] * (1-dc) * dr + g[r0+1, c0+1] * dc * dr)

def b64_i16(arr):
    return base64.b64encode(np.asarray(arr).astype("<i2").tobytes()).decode()

# ---------------- buildings ----------------
def hsh(s, n):
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16) % n

buildings = []
bpolys = []
# --- LoD2 models of the LGL-BW (real roof shapes and heights), from lod2_import.py, where available ---
# your house and garage stay out: index.html models them by hand (same points as HOME_PTS there, x / north)
HOME_PTS = [Point(-25.0, 11.95), Point(-26.15, 20.15)]
lod2 = json.load(open("lod2.json")) if os.path.exists("lod2.json") else []
roof_colors = json.load(open("roof_colors.json")) if os.path.exists("roof_colors.json") else {}
# orthophoto textures (dop_ortho.py): zones of the ground / roof textures and the box the photos cover
ortho = json.load(open("ortho.json")) if os.path.exists("ortho.json") else None
roof_tex = ortho["zones"] if ortho else []
GARAGE_SHED = {2463, 2464, 2465, 2723, 1313, 2523, 2513}
lod2_fp = []
for L in lod2:
    fp = Polygon(L["fp"])
    if not fp.is_valid: fp = fp.buffer(0)
    if fp.is_empty or not SQUARE.contains(fp.centroid): continue
    if any(fp.buffer(0.3).contains(h) for h in HOME_PTS): continue
    fcls, _, fcode = (L["func"] or "").partition("_")
    code = int(fcode) if fcode.isdigit() else 0
    if fcls == "53001": continue                       # bridges and the like
    a = fp.area
    kind = 0
    if fcls == "51009": kind = 4                       # roof on posts (carport, canopy)
    elif code in GARAGE_SHED or (a < 30 and not 1000 <= code < 2000): kind = 3
    elif 2720 <= code <= 2729: kind = 2
    elif code >= 2000 or fcls in ("51002", "51003"): kind = 1
    zb = min(ground(x, y) for x, y in fp.exterior.coords) - 0.4
    roofs = []
    for r in L["roofs"]:
        q = []
        for x, y, h in r:
            v = [r1(x), r1(-y), r1(max(0.0, h - L["g"]))]
            if not q or q[-3:] != v: q += v
        if len(q) >= 6 and q[-3:] == q[:3]: q = q[:-3]
        if len(q) >= 9: roofs.append(q)
    if not roofs: continue
    tex = 0
    if L["id"] in roof_colors:
        for zi, Z in enumerate(roof_tex):
            if all(Z["x0"] <= q[i] <= Z["x0"] + Z["size"] and Z["z0"] <= q[i + 1] <= Z["z0"] + Z["size"] for q in roofs for i in range(0, len(q), 3)):
                tex = zi + 1; break
    b = {"f": roofs, "b": r1(zb), "k": kind, "c": hsh(L["id"], 1000), "r": 0 if L["rt"] == "1000" else 1, "_fp": fp}
    if tex: b["t"] = tex
    elif L["id"] in roof_colors: b["rc"] = roof_colors[L["id"]]
    buildings.append(b)
    lod2_fp.append(fp)
    bpolys.append((fp, a, kind >= 3))
print("LoD2 buildings", len(buildings))
lod2_tree = STRtree(lod2_fp)

def covered_by_lod2(g):
    """an Overture footprint that a LoD2 building already stands on"""
    for j in lod2_tree.query(g):
        inter = g.intersection(lod2_fp[j]).area
        if inter > 0.3 * g.area or inter > 0.3 * lod2_fp[j].area:
            return j
    return None

for g, p in load("buildings"):
    if p.get("is_underground"): continue
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda q: q.area)
    if not SQUARE.contains(g.centroid): continue
    g = g.simplify(0.15)
    if g.is_empty or g.area < 6: continue
    j = covered_by_lod2(g) if lod2_fp and not any(g.contains(h) for h in HOME_PTS) else None
    if j is not None:
        if p.get("names") and p["names"].get("primary"):
            buildings[j]["n"] = p["names"]["primary"]
        continue
    ring = list(g.exterior.coords)[:-1]
    if Polygon(ring).exterior.is_ccw is False:
        ring = ring[::-1]           # counter-clockwise seen from above (x east, y north)
    a = g.area; cls = p.get("class") or ""; sub = p.get("subtype") or ""
    h = p.get("height")
    rect = g.minimum_rotated_rectangle
    rect_like = a / rect.area > 0.84
    big = a > 420 or sub in ("commercial", "industrial", "civic", "education") and a > 200
    small = a < 42 or cls in ("garage", "garages", "shed", "carport", "roof")
    pts = list(rect.exterior.coords)[:4]
    e1 = math.dist(pts[0], pts[1]); e2 = math.dist(pts[1], pts[2])
    short = min(e1, e2); long_ = max(e1, e2)
    roof, rh = 0, 0.0
    if small:
        eave = min(max(h or 2.8, 2.4), 3.4)
    elif big:
        eave = min(max((h or 7) * 1.1, 5), 20)
        if rect_like and short < 16 and sub in ("agricultural", "outbuilding", "religious", ""):
            roof = 1
            rh = short / 2 * math.tan(math.radians(25))
    else:
        # detached houses here have one or two storeys: cap outliers in the measured heights
        eave = min(max((h * 1.15 + 0.8) if h else 5.8, 3.2), 7.4 if a < 250 else 10)
        if rect_like:
            pitch = 30 + hsh(p["id"] + "p", 16)            # 30..45 degrees
            rh = min(short / 2 * math.tan(math.radians(pitch)), 7)
            roof = 2 if long_ / short < 1.22 else 1         # hip (Zeltdach) for square-ish houses
            if hsh(p["id"] + "r", 10) == 0: roof, rh = 0, 0  # some flat-roof modern houses
    zs = [ground(x, y) for x, y in ring]
    zb = min(zs) - 0.4
    # roof rectangle with eaves overhang, ordered so q0-q1 is a long side
    q = pts
    if e1 < e2: q = q[1:] + q[:1]
    if roof:
        c = rect.centroid
        q = [(c.x + (x - c.x) * (1 + 0.5 / (math.dist((x, y), (c.x, c.y)) or 1)), c.y + (y - c.y) * (1 + 0.5 / (math.dist((x, y), (c.x, c.y)) or 1))) for x, y in q]
    kind = 0
    if sub in ("commercial", "industrial", "civic", "education") or (big and not roof): kind = 1
    if sub == "agricultural" or cls in ("barn", "farm_auxiliary"): kind = 2
    if small: kind = 3
    buildings.append({
        "p": [r1(v) for xy in ring for v in (xy[0], -xy[1])],
        "b": r1(zb), "e": r1(zb + 0.4 + eave), "r": roof, "h": r1(rh),
        "q": [r1(v) for xy in q for v in (xy[0], -xy[1])] if roof else None,
        "k": kind, "c": hsh(p["id"], 1000),
        **({"n": p["names"]["primary"]} if p.get("names") and p["names"].get("primary") else {}),
    })
    bpolys.append((g, a, small))
print("buildings", len(buildings))

# ---------------- flat layers (drawn onto the ground texture) ----------------
def clip_lines(g):
    g = g.intersection(SQUARE.buffer(30))
    if g.is_empty: return []
    gs = g.geoms if hasattr(g, "geoms") else [g]
    return [[r1(v) for xy in l.coords for v in (xy[0], -xy[1])] for l in gs if l.geom_type == "LineString" and l.length > 0.5]

def clip_polys(g):
    g = g.intersection(SQUARE.buffer(30))
    if g.is_empty: return []
    gs = g.geoms if hasattr(g, "geoms") else [g]
    out = []
    for pg in gs:
        if pg.geom_type != "Polygon" or pg.area < 4: continue
        pg = pg.simplify(0.4)
        rings = [pg.exterior] + list(pg.interiors)
        out.append([[r1(v) for xy in rg.coords for v in (xy[0], -xy[1])] for rg in rings])
    return out

roads, road_geoms = [], []
names_by = {}
for g, p in load("segments"):
    cls = p.get("class") or p.get("subtype")
    if p.get("subtype") == "rail": cls = "rail"
    name = (p.get("names") or {}).get("primary")
    for l in clip_lines(g):
        roads.append({"c": cls, "p": l})
    road_geoms.append((g, cls))
    if name: names_by.setdefault(("r", name), []).append(g)

areas = []
for g, p in load("land_cover"):
    if p.get("subtype") in ("forest", "crop", "shrub", "grass", "wetland"):
        for pg in clip_polys(g): areas.append({"c": "lc_" + p["subtype"], "p": pg})
for g, p in load("land_use"):
    for pg in clip_polys(g): areas.append({"c": p.get("class") or p.get("subtype"), "s": p.get("subtype"), "p": pg})
for g, p in load("infrastructure"):
    if g.geom_type in ("Polygon", "MultiPolygon") and p.get("subtype") in ("transit", "power"):
        for pg in clip_polys(g): areas.append({"c": p.get("class"), "s": "infra", "p": pg})
water_polys, water_lines = [], []
water_geoms = []
for g, p in load("water"):
    if g.geom_type in ("Polygon", "MultiPolygon"):
        for pg in clip_polys(g): water_polys.append({"c": p.get("class"), "p": pg})
        water_geoms.append(g)
    elif g.geom_type in ("LineString", "MultiLineString"):
        for l in clip_lines(g): water_lines.append({"c": p.get("class"), "p": l, **({"n": p["names"]["primary"]} if p.get("names") and p["names"].get("primary") else {})})
        water_geoms.append(g)
        nm = (p.get("names") or {}).get("primary")
        if nm and g.geom_type == "LineString": names_by.setdefault(("w", nm), []).append(g)

from shapely.ops import linemerge
labels = []
inner_sq = SQUARE.buffer(-25)
for (kind, nm), gs in names_by.items():
    m = linemerge(gs)
    for l in (m.geoms if hasattr(m, "geoms") else [m]):
        part = l.intersection(inner_sq)
        for q in (part.geoms if hasattr(part, "geoms") else [part]):
            if q.geom_type == "LineString" and q.length > 45:
                q = q.simplify(1.5)
                labels.append({"n": nm, "w": 1 if kind == "w" else 0, "p": [r1(v) for xy in q.coords for v in (xy[0], -xy[1])]})
print("labels", len(labels))
# ---------------- trees (decorative, placed by rule) ----------------
rng = random.Random(1860)
WIDTH = {"primary": 8, "secondary": 7.5, "tertiary": 7, "residential": 6, "unclassified": 5.5, "living_street": 5,
         "service": 3.5, "track": 3, "footway": 2, "path": 1.5, "cycleway": 2, "steps": 2, "rail": 4}
road_buf = shapely.unary_union([g.buffer(WIDTH.get(c, 3) / 2 + 1.8) for g, c in road_geoms])
bld_buf = shapely.unary_union([g.buffer(2.2) for g, _, _ in bpolys])
water_buf = shapely.unary_union([g.buffer(2.5) for g in water_geoms]) if water_geoms else Polygon()
blocked = shapely.unary_union([road_buf, bld_buf, water_buf])
shapely.prepare(blocked)
houses = [g for g, a, small in bpolys if 50 < a < 450]
garden_zone = shapely.unary_union([g.buffer(20) for g in houses])
paved = []
for g, p in load("land_use"):
    if p.get("subtype") in ("developed", "agriculture") or p.get("class") in ("parking", "playground"):
        paved.append(g)
for g, p in load("infrastructure"):
    if g.geom_type == "Polygon": paved.append(g)
garden_zone = garden_zone.difference(shapely.unary_union(paved)) if paved else garden_zone
shapely.prepare(garden_zone)

trees = []   # x, y(ground), z, scale*100, type (0 broadleaf, 1 conifer, 2 bush, 3 fruit tree)
tree_cols = {}   # index -> crown colour from the orthophoto (RGB565)
def in_new_quarter(x, z):
    """the new quarter (built from about 2015 on), same box as inNewQuarter() in index.html"""
    return -130 < x < 210 and -80 < z < 130 or -130 < x < 60 and -160 < z <= -80

# where the orthophoto lies on the ground, the trees found on it replace the trees placed by rule
def on_photo(x, y):
    return ortho is not None and ortho["cover"][0] + 15 < x < ortho["cover"][2] - 15 and ortho["cover"][1] + 15 < -y < ortho["cover"][3] - 15

def add_tree(x, y, s, t):
    if abs(x) > H - 2 or abs(y) > H - 2: return
    if on_photo(x, y): return
    if t != 2 and in_new_quarter(x, -y): s *= 0.5      # the photos show only young trees there
    trees.append((x, ground(x, y), -y, s, t))

def scatter(poly, step, prob, types, smin, smax, check=True):
    shapely.prepare(poly)
    x0, y0, x1, y1 = poly.bounds
    y = y0
    while y < y1:
        x = x0
        while x < x1:
            px, py = x + rng.uniform(-step * .4, step * .4), y + rng.uniform(-step * .4, step * .4)
            if rng.random() < prob:
                pt = Point(px, py)
                if poly.contains(pt) and (not check or not blocked.contains(pt)):
                    add_tree(px, py, rng.uniform(smin, smax), rng.choice(types))
            x += step
        y += step

scatter(garden_zone.intersection(SQUARE), 6.0, 0.10, [0, 0, 0, 1, 2, 2, 3], 0.55, 1.15)
for g, p in load("land_cover"):
    if p.get("subtype") == "forest":
        scatter(g.intersection(SQUARE), 6.0, 0.75, [0, 0, 0, 1, 1], 0.9, 1.5)
for g, p in load("land_use"):
    if p.get("class") == "orchard":
        scatter(g.intersection(SQUARE), 10.0, 0.85, [3], 0.8, 1.2)
    if p.get("class") in ("grass", "park", "village_green", "garden") :
        scatter(g.intersection(SQUARE), 10.0, 0.12, [0, 2], 0.7, 1.3)
for g, p in load("water"):
    if p.get("subtype") in ("stream", "canal") and g.geom_type == "LineString":
        d = 3.0
        while d < g.length:
            for side in (-1, 1):
                if rng.random() < 0.55:
                    pt = g.interpolate(d); pt2 = g.interpolate(min(d + 0.5, g.length))
                    dx, dy = pt2.x - pt.x, pt2.y - pt.y; L = math.hypot(dx, dy) or 1
                    off = side * rng.uniform(3.2, 6.5)
                    q = Point(pt.x - dy / L * off, pt.y + dx / L * off)
                    if not road_buf.contains(q) and not bld_buf.contains(q):
                        add_tree(q.x, q.y, rng.uniform(0.7, 1.3), rng.choice([0, 0, 2]))
            d += rng.uniform(5, 9)
for g, p in load("infrastructure"):
    if p.get("class") == "hedge" and g.geom_type == "LineString":
        d = 0.0
        while d < g.length:
            pt = g.interpolate(d); add_tree(pt.x, pt.y, rng.uniform(0.45, 0.6), 2); d += 1.6
if ortho and os.path.exists("trees_dop.json"):
    n0 = len(trees)
    for x, z, r, col in json.load(open("trees_dop.json")):
        if not on_photo(x, -z): continue
        if r < 1.0: trees.append((x, ground(x, -z), z, r / 1.5, 2))       # bush, crown radius 1.5 * scale
        else: trees.append((x, ground(x, -z), z, r / 2.7, 0))             # tree, crown radius 2.7 * scale
        tree_cols[len(trees) - 1] = col
    print("trees from the orthophoto", len(trees) - n0)
print("trees", len(trees))

lamps = []
for g, p in load("infrastructure"):
    if p.get("class") == "street_lamp" and g.geom_type == "Point" and SQUARE.contains(g):
        lamps += [r1(g.x), r1(ground(g.x, g.y)), r1(-g.y)]

data = {
    "meta": {"lat": LAT0, "lon": LON0, "H": H, "OUT": OUT, "stepIn": STEP_IN, "stepOut": STEP_OUT,
             "nIn": n_in, "nOut": n_out, "FAR": FAR, "stepFar": STEP_FAR, "nFar": n_far, "baseElev": round(base_elev, 1)},
    "terrainIn": b64_i16(np.round(inner * 10)),
    "terrainOut": b64_i16(np.round(outer * 10)),
    "terrainFar": b64_i16(np.round(far * 10)),
    "buildings": buildings,
    "roads": roads, "areas": areas, "waterPolys": water_polys, "waterLines": water_lines,
    "trees": b64_i16(np.round(np.array(trees) * np.array([10, 10, 10, 100, 1])).reshape(-1)) if trees else "",
    "treeCols": base64.b64encode(np.array([tree_cols.get(i, 0) for i in range(len(trees))], dtype="<u2").tobytes()).decode() if tree_cols else "",
    "lamps": lamps, "labels": labels,
    **({"ortho": ortho} if ortho else {}),
}
# corrections read off the drone photos (roof shape, ridge, colours, solar panels)
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from photo_overrides import apply as apply_photo_overrides
apply_photo_overrides(buildings)
for b in buildings: b.pop("_fp", None)
json.dump(data, open("data.json", "w"), separators=(",", ":"), ensure_ascii=False)
print("data.json", os.path.getsize("data.json") // 1024, "KB")
