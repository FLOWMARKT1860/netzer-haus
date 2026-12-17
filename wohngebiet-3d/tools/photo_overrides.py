"""Per-building corrections read off the drone photos.

Each entry names a point inside the building's footprint (local metres: x east, z south,
as in data.json) and what the photos show:
  r      roof: 0 flat, 1 gable (Satteldach), 2 hip (Walmdach / Zeltdach)
  ridge  'ns' or 'ew': direction of the ridge (gable roofs), roughly along x or z
  pitch  roof pitch in degrees (default 35 for gable, 28 for hip)
  rc/wc  roof and wall colour, w2 colour of the upper storey if it differs
  pv     solar panels on the roof face pointing 'n', 'e', 's', 'w', both long faces 'b', or none '0'
  eave   eave height above the lowest ground point, metres (garages)
The id is the building's index in data.json when the entry was written (for reference only).

Run standalone to patch an existing data.json:  python3 photo_overrides.py ../data.json
"""
import json, math, sys
from shapely.geometry import Point, Polygon

WHITE, ANTH, DARK, BLACK = '#f4f4f1', '#45494e', '#3f4247', '#2f3236'

OVERRIDES = [
    # --- new quarter, row along the field track (photos 4 and 6), north to south ---
    dict(id=1243, at=[-84.6, -92.5], r=2, rc='#4a4e53', wc=WHITE, pv='0'),
    dict(id=1242, at=[-75.3, -87.1], r=0, rc='#8f9194', wc='#f2f2ef'),
    dict(id=1237, at=[-52.6, -102.5], r=1, rc='#d4572f', wc='#b8653a', pv='0'),
    dict(id=1240, at=[-67.6, -83.2], r=1, ridge='ew', rc=ANTH, wc=WHITE, pv='s'),
    dict(id=1241, at=[-61.7, -77.4], r=2, rc='#55595e', wc=WHITE, pv='0'),
    dict(id=1239, at=[-44.3, -59.8], r=1, ridge='ns', rc=ANTH, wc=WHITE, pv='w'),
    dict(id=1209, at=[-35.6, -45.1], r=1, rc='#50545a', wc=WHITE, pv='0'),
    dict(id=1220, at=[-32.4, -35.7], r=1, ridge='ns', rc='#4a4e53', wc=WHITE, pv='w'),
    dict(id=1206, at=[-17.1, 8.6], r=1, ridge='ns', rc='#4a4d52', wc=WHITE, pv='0'),
    dict(id=1207, at=[-14.2, 19.6], r=2, rc='#45484c', wc=WHITE, pv='0', eave=3.0),
    dict(id=1208, at=[-10.2, 27.9], r=2, rc=DARK, wc=WHITE, pv='w'),
    dict(id=1204, at=[-6.0, 40.9], r=2, rc=DARK, wc=WHITE, pv='0'),
    dict(id=1203, at=[-5.0, 48.7], r=2, rc=DARK, wc=WHITE, pv='w'),
    dict(id=1201, at=[0.3, 59.6], r=0, rc='#9b9a96', wc=WHITE),
    dict(id=1202, at=[1.4, 67.6], r=2, rc=DARK, wc=WHITE, pv='w'),
    dict(id=1198, at=[6.7, 83.2], r=2, rc='#45484c', wc=WHITE, pv='0'),
    dict(id=1197, at=[16.3, 109.6], r=2, rc='#45484c', wc=WHITE, pv='w'),
    # --- new quarter, second row and north part ---
    dict(id=1214, at=[1.5, -22.4], r=2, rc=DARK, wc=WHITE, pv='0'),
    dict(id=1213, at=[8.9, -0.9], r=1, rc=DARK, wc=WHITE, pv='0'),
    dict(id=1216, at=[19.8, -57.9], r=1, ridge='ns', rc=DARK, wc='#efece6', pv='w'),
    dict(id=1221, at=[-15.2, -74.7], r=1, rc='#55595e', wc='#e9d3cf', pv='0'),
    dict(id=1236, at=[-43.8, -121.3], r=1, ridge='ew', rc='#4b4f55', wc=WHITE, pv='0'),
    dict(id=1352, at=[-63.0, -127.2], r=1, ridge='ns', rc=ANTH, wc=WHITE, pv='w'),
    # --- Paradiesstrasse and the rows behind it (photos 1 to 3), south to north ---
    dict(id=1195, at=[193.8, 58.9], r=1, rc='#4f5358', wc=WHITE, pv='0'),
    dict(id=1196, at=[186.4, 31.8], r=1, ridge='ns', rc=BLACK, wc='#efe6c8', pv='0'),
    dict(id=1190, at=[180.9, 9.6], r=1, ridge='ns', rc=BLACK, wc=WHITE, pv='0'),
    dict(id=1102, at=[174.9, -17.5], r=1, ridge='ns', rc=BLACK, wc=WHITE, w2='#3b3e43', pv='0'),
    dict(id=1099, at=[165.3, -35.8], r=1, ridge='ns', rc=BLACK, wc='#7d7079', pv='e'),
    dict(id=1100, at=[171.6, -40.4], r=0, rc='#4a4c50', wc='#7d7079'),
    dict(id=1110, at=[159.1, -67.5], r=0, rc='#7f8285', wc='#5a5d61'),
    dict(id=1111, at=[162.0, -76.8], r=0, rc='#8c8f92', wc=WHITE),
    dict(id=1112, at=[157.1, -92.4], r=1, ridge='ew', rc='#8a3a2c', wc='#efe0b0', pv='s'),
    dict(id=1115, at=[152.7, -101.3], r=2, rc='#8a3a2c', wc='#efe0b0', pv='0', eave=2.8),
    dict(id=1113, at=[149.7, -116.4], r=1, ridge='ew', rc='#7e2a2a', wc=WHITE, pv='0'),
    dict(id=1114, at=[143.7, -123.0], r=2, rc='#7e2a2a', wc=WHITE, pv='0', eave=2.8),
    dict(id=1116, at=[125.9, -111.1], r=1, ridge='ew', rc='#c8603a', wc='#f3eee2', pv='0'),
    dict(id=1404, at=[89.9, -124.9], r=1, ridge='ew', rc='#4b4f55', wc=WHITE, pv='0'),
    dict(id=1406, at=[118.4, -135.3], r=1, ridge='ew', rc='#55595e', wc='#f1ead8', pv='s'),
    dict(id=1407, at=[143.5, -142.8], r=1, ridge='ew', rc='#d0642f', wc='#f4efe4', pv='0'),
    dict(id=1408, at=[133.5, -140.7], r=2, rc='#d0642f', wc='#f4efe4', pv='0', eave=2.8),
    dict(id=1401, at=[76.7, -174.3], r=1, ridge='ew', rc=DARK, wc='#f1ece0', pv='s'),
    dict(id=1400, at=[110.2, -178.3], r=1, ridge='ew', rc='#c8705a', wc=WHITE, pv='s'),
    dict(id=1381, at=[61.6, -225.2], r=1, ridge='ew', rc='#b8352f', wc=WHITE, pv='0'),
    dict(id=1104, at=[146.1, -10.5], r=1, ridge='ns', rc=DARK, wc=WHITE, pv='0'),
    dict(id=1186, at=[154.2, 17.4], r=1, ridge='ns', rc=DARK, wc=WHITE, pv='0'),
    dict(id=1185, at=[135.9, 23.6], r=1, rc=DARK, wc='#e9d68a', pv='0'),
    dict(id=1183, at=[145.6, 39.0], r=1, rc='#4a4d52', wc='#8b3a3a', pv='0'),
    dict(id=1191, at=[170.4, 33.2], r=1, rc='#9a4a3a', wc=WHITE, pv='0'),
    dict(id=1182, at=[139.0, 74.6], r=2, rc=DARK, wc=WHITE, pv='0'),
    dict(id=1117, at=[103.0, -80.7], r=1, ridge='ew', rc='#8e9297', wc=WHITE, pv='0'),
    dict(id=1108, at=[135.2, -63.8], r=1, ridge='ew', rc='#55595e', wc=WHITE, pv='0'),
]


def _rect(poly):
    """Minimum rotated rectangle corners (x, z) of a footprint."""
    return list(poly.minimum_rotated_rectangle.exterior.coords)[:4]


def _roof_quad(pts, ridge):
    """Order the rectangle so q0-q1 runs along the ridge, then add a 0.5 m overhang."""
    e1 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    along_x = abs(e1[0]) >= abs(e1[1])
    want_x = ridge == 'ew'
    if ridge is None:
        if math.hypot(*e1) < math.dist(pts[1], pts[2]):
            pts = pts[1:] + pts[:1]
    elif along_x != want_x:
        pts = pts[1:] + pts[:1]
    cx = sum(p[0] for p in pts) / 4; cz = sum(p[1] for p in pts) / 4
    out = []
    for x, z in pts:
        d = math.hypot(x - cx, z - cz) or 1
        k = 1 + 0.5 / d
        out.append((cx + (x - cx) * k, cz + (z - cz) * k))
    return pts, out


def apply(buildings, overrides=OVERRIDES, verbose=False):
    # LoD2 buildings (field 'f') carry their footprint as '_fp' in x / north while the data is being built
    polys = [Polygon([(x, -y) for x, y in b['_fp'].exterior.coords]) if '_fp' in b else Polygon(list(zip(b['p'][0::2], b['p'][1::2])))
             if 'p' in b else Polygon() for b in buildings]
    done = 0
    for o in overrides:
        at = o.get('at')
        if at is None:
            b = buildings[o['id']]
            at = list(polys[o['id']].representative_point().coords[0])
            o['at'] = [round(at[0], 1), round(at[1], 1)]
        pt = Point(*o['at'])
        hit = [i for i, pg in enumerate(polys) if pg.contains(pt)]
        if not hit:
            print('override: no building at', o['at'], o.get('id')); continue
        i = hit[0]; b = buildings[i]
        if 'f' in b:
            # the LoD2 model already has the measured roof; keep only what the aerial view cannot show,
            # and roof colour / panels where no orthophoto texture covers the roof
            for k in ('wc', 'w2') + (() if b.get('t') else ('rc', 'pv')):
                if k in o:
                    b[k] = o[k]
            b['o'] = 1
            done += 1
            continue
        if 'eave' in o:
            b['e'] = round(b['b'] + 0.4 + o['eave'], 1)
        r = o.get('r', b['r'])
        if r:
            pts, q = _roof_quad(_rect(polys[i]), o.get('ridge'))
            L = math.dist(pts[0], pts[1]); Wd = math.dist(pts[1], pts[2])
            pitch = o.get('pitch', 35 if r == 1 else 28)
            b['h'] = round(min(Wd / 2 * math.tan(math.radians(pitch)), 7), 1)
            b['q'] = [round(v, 1) for xy in q for v in xy]
        else:
            b['h'] = 0; b['q'] = None
        b['r'] = r
        for k in ('rc', 'wc', 'w2', 'pv'):
            if k in o:
                b[k] = o[k]
        b['o'] = 1                      # looked at on the photos
        done += 1
        if verbose:
            print(i, o.get('id'), 'r', r, o.get('ridge', ''), o.get('pv', ''))
    print('photo overrides applied:', done, 'of', len(overrides))
    return buildings


if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else 'data.json'
    data = json.load(open(path))
    apply(data['buildings'], verbose='-v' in sys.argv)
    json.dump(data, open(path, 'w'), separators=(',', ':'), ensure_ascii=False)
