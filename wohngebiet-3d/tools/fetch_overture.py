"""Fetch Overture Maps features inside a bbox via HTTP range requests (anonymous S3)."""
import io, json, sys, re, threading
from concurrent.futures import ThreadPoolExecutor
import requests
import pyarrow.parquet as pq
import pyarrow as pa
import shapely.wkb

BASE = "https://overturemaps-us-west-2.s3.amazonaws.com/"
REL = "release/2026-11-18.0"
XMIN, XMAX, YMIN, YMAX = 9.488, 9.512, 47.994, 48.010

_local = threading.local()
def sess():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s

class RangeFile(io.RawIOBase):
    def __init__(self, url):
        self.url = url
        r = sess().get(url, headers={"Range": "bytes=-524288"}, timeout=60)
        r.raise_for_status()
        self.size = int(r.headers["Content-Range"].split("/")[1])
        self.tail = r.content
        self.tail_start = self.size - len(self.tail)
        self.pos = 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos
    def read(self, n=-1):
        if n is None or n < 0: n = self.size - self.pos
        end = min(self.size, self.pos + n)
        if self.pos >= self.tail_start:
            data = self.tail[self.pos - self.tail_start:end - self.tail_start]
        else:
            r = sess().get(self.url, headers={"Range": f"bytes={self.pos}-{end-1}"}, timeout=120)
            r.raise_for_status(); data = r.content
        self.pos += len(data)
        return data
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)

def list_keys(prefix):
    keys, token = [], None
    while True:
        p = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if token: p["continuation-token"] = token
        t = requests.get(BASE, params=p, timeout=60).text
        keys += re.findall(r"<Key>([^<]+)</Key>", t)
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", t)
        if not m: break
        token = m.group(1)
    return [k for k in keys if k.endswith(".parquet") or "part-" in k]

def stats_hit(md, rg):
    g = md.row_group(rg)
    vals = {}
    for c in range(g.num_columns):
        col = g.column(c)
        if col.path_in_schema in ("bbox.xmin", "bbox.xmax", "bbox.ymin", "bbox.ymax") and col.statistics and col.statistics.has_min_max:
            vals[col.path_in_schema] = (col.statistics.min, col.statistics.max)
    if len(vals) < 4: return True
    return not (vals["bbox.xmin"][0] > XMAX or vals["bbox.xmax"][1] < XMIN or
                vals["bbox.ymin"][0] > YMAX or vals["bbox.ymax"][1] < YMIN)

def scan(key, columns):
    f = RangeFile(BASE + key)
    pf = pq.ParquetFile(f)
    md = pf.metadata
    hits = [i for i in range(md.num_row_groups) if stats_hit(md, i)]
    out = []
    names = set(pf.schema_arrow.names)
    cols = [c for c in columns if c in names]
    for i in hits:
        t = pf.read_row_group(i, columns=cols)
        b = t.column("bbox").to_pylist()
        keep = [j for j, x in enumerate(b) if not (x["xmin"] > XMAX or x["xmax"] < XMIN or x["ymin"] > YMAX or x["ymax"] < YMIN)]
        if keep:
            out.append(t.take(pa.array(keep)))
    return key, len(hits), out

def run(theme, columns, outname):
    keys = list_keys(f"{REL}/{theme}/")
    print(theme, len(keys), "files", flush=True)
    tables = []
    with ThreadPoolExecutor(8) as ex:
        for key, nh, out in ex.map(lambda k: scan(k, columns), keys):
            if nh: print("  hit", key.split("/")[-1][:40], nh, "row groups,", sum(t.num_rows for t in out), "rows", flush=True)
            tables += out
    feats = []
    for t in tables:
        for row in t.to_pylist():
            g = shapely.wkb.loads(row.pop("geometry"))
            row.pop("bbox", None)
            feats.append({"type": "Feature", "geometry": shapely.geometry.mapping(g), "properties": row})
    json.dump({"type": "FeatureCollection", "features": feats}, open(outname, "w"), default=str)
    print(theme, "->", len(feats), "features", flush=True)

if __name__ == "__main__":
    which = sys.argv[1]
    cfg = {
        "buildings": ("theme=buildings/type=building", ["id", "geometry", "bbox", "height", "num_floors", "roof_shape", "roof_height", "class", "subtype", "names", "is_underground", "min_height"]),
        "segments": ("theme=transportation/type=segment", ["id", "geometry", "bbox", "subtype", "class", "names", "road_surface", "road_flags"]),
        "water": ("theme=base/type=water", ["id", "geometry", "bbox", "subtype", "class", "names", "is_intermittent"]),
        "land_use": ("theme=base/type=land_use", ["id", "geometry", "bbox", "subtype", "class", "names", "surface"]),
        "land_cover": ("theme=base/type=land_cover", ["id", "geometry", "bbox", "subtype"]),
        "infrastructure": ("theme=base/type=infrastructure", ["id", "geometry", "bbox", "subtype", "class", "names"]),
    }
    theme, cols = cfg[which]
    run(theme, cols, f"{which}.geojson")
