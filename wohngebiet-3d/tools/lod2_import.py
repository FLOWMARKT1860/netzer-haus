"""Read the LGL-BW LoD2 building models (CityGML 1.0, UTM32 / DHHN2016) and write lod2.json in local metres.

Usage: python3 lod2_import.py lod2.json LoD2_32_535_5316_2_bw.zip LoD2_32_537_5316_2_bw.zip ...
(zips or extracted .gml files). Source: LGL-BW, www.lgl-bw.de, Datenlizenz Deutschland - Namensnennung 2.0.

Each building in the output: id, func (ALKIS Gebaeudefunktion), rt (roof type of its largest roof part),
g (lowest ground height, m DHHN2016), fp (footprint ring, local x/north), roofs (polygons of [x, north, height]).
"""
import sys, json, math, zipfile
import numpy as np
from lxml import etree
from pyproj import Transformer
from shapely.geometry import Polygon
from shapely.ops import unary_union

LAT0, LON0 = 48.00198, 9.50019
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110574.0
G = '{http://www.opengis.net/gml}'
B = '{http://www.opengis.net/citygml/building/1.0}'
MEMBER = '{http://www.opengis.net/citygml/1.0}cityObjectMember'
KINDS = {B + 'RoofSurface': 'R', B + 'GroundSurface': 'G'}
T = Transformer.from_crs('EPSG:25832', 'EPSG:4326', always_xy=True)


def rings(el):
    out = []
    for poly in el.iter(G + 'Polygon'):
        pl = poly.find(G + 'exterior/' + G + 'LinearRing/' + G + 'posList')
        if pl is None:
            continue
        v = np.array(pl.text.split(), float).reshape(-1, 3)
        out.append(v)
    return out


def parse_building(bel):
    """One building with its parts: [(roofType, [(kind, ring)])] plus building-level function."""
    parts, func = [], None
    def walk(el):
        nonlocal func
        rt, surf = None, []
        for ch in el:
            if ch.tag == B + 'roofType':
                rt = ch.text
            elif ch.tag == B + 'function' and func is None:
                func = ch.text
            elif ch.tag == B + 'boundedBy':
                for s in ch:
                    k = KINDS.get(s.tag)
                    if k:
                        surf += [(k, r) for r in rings(s)]
            elif ch.tag == B + 'consistsOfBuildingPart':
                for bp in ch:
                    if bp.tag == B + 'BuildingPart':
                        walk(bp)
        if surf:
            parts.append((rt, surf))
    walk(bel)
    return bel.get(G + 'id'), func, parts


def sources(paths):
    for p in paths:
        if p.endswith('.zip'):
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    if n.lower().endswith('.gml'):
                        with z.open(n) as f:
                            yield n, f
        else:
            with open(p, 'rb') as f:
                yield p, f


def to_local(v):
    lon, lat = T.transform(v[:, 0], v[:, 1])
    return np.column_stack(((np.asarray(lon) - LON0) * KX, (np.asarray(lat) - LAT0) * KY, v[:, 2]))


out = []
for name, f in sources(sys.argv[2:]):
    n0 = len(out)
    for ev, el in etree.iterparse(f, events=('end',), tag=B + 'Building', resolve_entities=False, no_network=True, huge_tree=True):
        if el.getparent() is None or el.getparent().tag != MEMBER:
            continue
        bid, func, parts = parse_building(el)
        el.clear()
        roofs, grounds, best = [], [], (0, None)
        for rt, surf in parts:
            area = 0
            for k, r in surf:
                loc = to_local(r)
                if k == 'R':
                    roofs.append(loc)
                    area += Polygon(loc[:, :2]).area if len(loc) >= 3 else 0
                else:
                    grounds.append(loc)
            if area > best[0]:
                best = (area, rt)
        if not roofs or not grounds:
            continue
        gp = [Polygon(g[:, :2]).buffer(0) for g in grounds if len(g) >= 4]
        fp = unary_union([g for g in gp if not g.is_empty])
        if fp.is_empty:
            continue
        if fp.geom_type != 'Polygon':
            fp = max(fp.geoms, key=lambda q: q.area)
        out.append({
            'id': bid, 'func': func, 'rt': best[1],
            'g': round(float(min(g[:, 2].min() for g in grounds)), 2),
            'fp': [[round(x, 2), round(y, 2)] for x, y in list(fp.exterior.coords)[:-1]],
            'roofs': [[[round(float(a), 2), round(float(b), 2), round(float(c), 2)] for a, b, c in r[:-1]] for r in roofs],
        })
    print(name, len(out) - n0, 'buildings', file=sys.stderr)
json.dump(out, open(sys.argv[1], 'w'), separators=(',', ':'))
print(len(out), 'buildings written', file=sys.stderr)
