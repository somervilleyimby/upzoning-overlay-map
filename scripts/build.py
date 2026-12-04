"""Rebuild lots.json and bld.json for the upzoning explainer from public data.
Inputs (in data/raw): MassGIS L3 parcels for Somerville (FY25), Somerville zoning,
MassGIS building structures, MBTA station coordinates."""
import json, math, os, re, sys
import numpy as np, geopandas as gpd, pyogrio
from shapely.geometry import Point, Polygon, LineString, box
from shapely.strtree import STRtree
from shapely.ops import unary_union
from shapely import affinity
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from walk import walk_to_lot

import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = os.path.join(ROOT, 'data', 'raw') + '/'
FT = 0.3048
HALF_MI = 0.5 * 1609.344
TOL = 0.0  # ft: parcel maps often draw a recorded 45 ft lot a foot or so short; such lots are flagged approximate
import zipfile
for z, d in (('parcels.zip', 'parcels'), ('zoning.zip', 'zoning')):
    if not os.path.isdir(R + d): zipfile.ZipFile(R + z).extractall(R + d)
GDB = R + 'parcels/M274_parcels_CY25_FY25_sde.gdb'

par = gpd.read_file(GDB, layer='M274TaxPar').to_crs(26986)
ass = pyogrio.read_dataframe(GDB, layer='M274Assess')
uc = pyogrio.read_dataframe(GDB, layer='M274UC_LUT')
zon = gpd.read_file(R + 'zoning/Zoning.shp').to_crs(26986)
bld = gpd.read_file(R + 'bld_raw.geojson').set_crs(26986, allow_override=True)

stations = gpd.GeoSeries.from_xy([-71.121815, -71.119149, -71.111003], [42.39674, 42.3884, 42.399889], crs=4326).to_crs(26986)
X0, Y0 = math.floor(par.total_bounds[0]) - 100, math.floor(par.total_bounds[1]) - 100

# ---------- assessor rollup per parcel ----------
ass['code3'] = ass.USE_CODE.astype(str).str.replace(r'[^0-9]', '', regex=True).str[:3].str.zfill(3)
desc = dict(zip(uc.USE_CODE.astype(str).str.zfill(3), uc.USE_DESC))
desc['102'] = 'Condominium'
def stories(s):
    try: v = float(re.findall(r'[\d.]+', str(s))[0]); return v if 0 < v < 30 else None
    except Exception: return None
def addr_of(rows):
    c = rows[rows.ADDR_NUM.astype(str).str.match(r'^\d') & (rows.ADDR_NUM.astype(str) != '0')]
    if not len(c): c = rows
    s = c.SITE_ADDR.dropna().astype(str).str.replace(r'\s+(#|UNIT|APT).*$', '', regex=True).str.strip()
    s = s[s != '']
    return s.mode().iloc[0] if len(s) else None
roll = {}
for loc, rows in ass.groupby('LOC_ID'):
    codes = rows.code3.tolist()
    code = '102' if codes.count('102') >= 1 and len(rows) > 1 else rows.code3.mode().iloc[0]
    land, b = rows.LAND_VAL.fillna(0).sum(), rows.BLDG_VAL.fillna(0).sum()
    st = [stories(v) for v in rows.STORIES]; st = [v for v in st if v]
    units = rows.UNITS.fillna(0).sum()
    if code == '102': units = max(units, len(rows))
    if units == 0: units = {'101': 1, '104': 2, '105': 3, '013': 2, '031': 1}.get(code, 4 if code in ('111', '112') else 0)
    roll[loc] = dict(code=code, lv=round(land / (land + b), 2) if land + b > 0 else None,
                     h=max(st) if st else None, hm=int(units), a=addr_of(rows),
                     pb=code.startswith('9'))
uses = sorted({r['code'] for r in roll.values()})
uidx = {c: i for i, c in enumerate(uses)}

# ---------- geometry prep ----------
def parts(g):
    gs = list(g.geoms) if g.geom_type == 'MultiPolygon' else [g]
    return [p for p in gs if p.area > 1]
par = par[~par.geometry.is_empty & par.geometry.notna() & par.POLY_TYPE.isin(['FEE','TAX'])].reset_index(drop=True)
par['geometry'] = par.geometry.buffer(0)
geoms = list(par.geometry)
tree = STRtree(geoms)
def outside_all(pt):
    for i in tree.query(pt):
        if geoms[i].contains(pt): return False
    return True

# blocks: connected groups of parcels
blocks = unary_union([g.buffer(1.2) for g in geoms])
blocks = list(blocks.geoms) if blocks.geom_type == 'MultiPolygon' else [blocks]
btree = STRtree(blocks)

# zoning by representative point
zgeo = list(zon.geometry); ztree = STRtree(zgeo)
def zone_at(pt):
    for i in ztree.query(pt):
        if zgeo[i].contains(pt): return str(zon.ZONECODE.iloc[i])
    return None

def street_edges(poly):
    """Edges whose outside, 3 m and 7 m out, is in no parcel."""
    ext = list(poly.exterior.coords)[:-1]
    out = []
    ccw = poly.exterior.is_ccw
    for i in range(len(ext)):
        (ax, ay), (bx, by) = ext[i], ext[(i + 1) % len(ext)]
        L = math.hypot(bx - ax, by - ay)
        if L < 0.8: continue
        nx, ny = (by - ay) / L, -(bx - ax) / L  # right-hand normal; outward if ring is ccw
        if not ccw: nx, ny = -nx, -ny
        mx, my = (ax + bx) / 2, (ay + by) / 2
        if all(outside_all(Point(mx + nx * d, my + ny * d)) for d in (3, 7)):
            out.append(((ax, ay), (bx, by), L))
    return out

def frame(poly, edges):
    """Pick the main street direction; return (angle, v_front) where v points into the lot."""
    longest = max(edges, key=lambda e: e[2])
    (ax, ay), (bx, by), _ = longest
    ang = math.atan2(by - ay, bx - ax)
    same = [e for e in edges if abs(math.sin(math.atan2(e[1][1] - e[0][1], e[1][0] - e[0][0]) - ang)) < math.sin(math.radians(20))]
    fr = sum(e[2] for e in same)
    return ang, same, fr

def to_uv(poly, ang, ox, oy):
    p = affinity.translate(poly, -ox, -oy)
    return affinity.rotate(p, -ang, origin=(0, 0), use_radians=True)
def from_uv(poly, ang, ox, oy):
    p = affinity.rotate(poly, ang, origin=(0, 0), use_radians=True)
    return affinity.translate(p, ox, oy)

def width_at(puv, v):
    line = LineString([(-1e4, v), (1e4, v)])
    seg = puv.intersection(line)
    if seg.is_empty: return 0.0
    segs = list(seg.geoms) if hasattr(seg, 'geoms') else [seg]
    return max((s.length for s in segs if s.geom_type == 'LineString'), default=0.0)

def max_building(puv, tier, lot_area):
    """Largest street-aligned rectangle inside the setbacks, capped by coverage and floor plate."""
    vmin, vmax = puv.bounds[1], puv.bounds[3]
    inner = puv.buffer(-5 * FT, join_style=2)
    va, vb = vmin + 10 * FT, vmax - 10 * FT
    if inner.is_empty or vb - va < 20 * FT: return None
    def urange(a, b):
        lo, hi = -1e9, 1e9
        for v in np.linspace(a, b, 9):
            seg = inner.intersection(LineString([(-1e4, v), (1e4, v)]))
            if seg.is_empty: return None
            segs = list(seg.geoms) if hasattr(seg, 'geoms') else [seg]
            s = max(segs, key=lambda s: s.length)
            x0, x1 = s.bounds[0], s.bounds[2]
            lo, hi = max(lo, x0), min(hi, x1)
            if hi - lo < 15 * FT: return None
        return lo, hi
    best = None
    for frac in (1.0, 0.85, 0.7, 0.55):
        b = va + (vb - va) * frac
        if b - va < 20 * FT: break
        ur = urange(va, b)
        if ur:
            best = (ur[0], ur[1], va, b); break
    if not best: return None
    u0, u1, a, b = best
    if tier == 2:
        if u1 - u0 > 50 * FT: m = (u0 + u1) / 2; u0, u1 = m - 25 * FT, m + 25 * FT
        if b - a > 64 * FT: b = a + 64 * FT
        if u1 - u0 < 26 * FT or b - a < 40 * FT: return None
    cap = 0.65 * lot_area
    if tier == 1: cap = min(cap, 7000 * FT * FT)
    if (u1 - u0) * (b - a) > cap: b = a + cap / (u1 - u0)
    if b - a < 20 * FT: return None
    return box(u0, a, u1, b)

def enc(ring):
    out, px, py = [], 0, 0
    for x, y in ring:
        ix, iy = round((x - X0) * 10), round((y - Y0) * 10)
        out += [ix - px, iy - py]; px, py = ix, iy
    return out

lots, loc_index = [], {}
st_pts = list(stations)
n = len(par)
for i, row in par.iterrows():
    if i % 1000 == 0: print(i, '/', n, file=sys.stderr)
    g = row.geometry
    ps = parts(g)
    if not ps: continue
    main = max(ps, key=lambda p: p.area)
    r = roll.get(row.LOC_ID, {})
    rp = g.representative_point()
    z = zone_at(rp)
    sl = [g.distance(s) for s in st_pts]
    dists = [walk_to_lot(main, k) if sl[k] < 1000 else math.inf for k in range(3)]
    nr = int(np.argmin(sl)) if min(dists) == math.inf else int(np.argmin(dists)); dm = min(dists) if min(dists) < math.inf else sl[nr] * 1.3
    L = dict(la=round(main.area / (FT * FT)), g=[enc(list(p.exterior.coords)[:-1]) for p in ps], nr=nr, d=round(dm / 1609.344, 2),
             z=z, a=r.get('a'), u=uidx.get(r.get('code'), None), lv=r.get('lv'), hm=r.get('hm', 0),
             pb=bool(r.get('pb', False)) or not r)
    if r.get('h'): L['h'] = r['h']
    hits = btree.query(rp)
    L['blk'] = int(next((j for j in hits if blocks[j].contains(rp)), -1))
    t = 0
    if z == 'NR':
        edges = street_edges(main)
        L['st'] = len(edges)
        if edges:
            best = None
            for seed in sorted(edges, key=lambda e: -e[2]):
                ang0 = math.atan2(seed[1][1] - seed[0][1], seed[1][0] - seed[0][0])
                same = [e for e in edges if abs(math.sin(math.atan2(e[1][1] - e[0][1], e[1][0] - e[0][0]) - ang0)) < math.sin(math.radians(20))]
                fr = sum(e[2] for e in same)
                ox, oy = seed[0]; ang = ang0
                puv = to_uv(main, ang, ox, oy)
                if puv.centroid.y < 0:
                    ang += math.pi; puv = to_uv(main, ang, ox, oy)
                vs = [to_uv(Point(p), ang, ox, oy).y for e in same for p in e[:2]]
                vf = min(vs)
                w70, w80 = width_at(puv, vf + 70 * FT), width_at(puv, vf + 80 * FT)
                frf, w70f, w80f = fr / FT, w70 / FT, w80 / FT
                tt = 1 if frf >= 45 - TOL and w80f >= 45 - TOL else 2 if frf >= 36 - TOL and w70f >= 36 - TOL else 0
                score = (tt == 1) * 3 + (tt == 2) * 2 + min(frf, w70f) / 1000
                if best is None or score > best[0]: best = (score, tt, ang, ox, oy, puv, frf, w70f, w80f)
                if len({round(e[2]) for e in [seed]}) and best[1] == 1: break
            _, t, ang, ox, oy, puv, frf, w70f, w80f = best
            L['fr'] = round(frf, 1); L['w6'] = round(w80f, 1)
            L['w'] = round(w80f if t == 1 else w70f, 1)
            inside = dm <= HALF_MI and not L['pb']
            if t and inside:
                L['t'] = t; L['e'] = True
                bx = max_building(puv, t, main.area)
                if bx is not None:
                    fp = from_uv(bx, ang, ox, oy)
                    s = 6 if t == 1 else 4
                    ar = fp.area / (FT * FT) * s
                    L['pl'] = dict(s=s, f=[[[round(x - X0, 2), round(y - Y0, 2)] for x, y in list(fp.exterior.coords)[:-1]]])
                # boundary cases worth flagging
                if (t == 1 and min(frf, w80f) < 46.5) or (t == 2 and min(frf, w70f) < 37.5): L['p'] = 1
            elif t:
                L['t'] = t  # big enough, but outside the overlay or exempt
                L['e'] = False
        else:
            L['w'] = 0
    if not L.get('e'): L['e'] = False
    if L['e'] is False and 't' in L and not (dm <= HALF_MI): pass
    loc_index[i] = len(lots)
    lots.append(L)

# pl.f must be relative to the same origin the decoder uses: decoder divides encoded dm by 10 -> meters from (X0, Y0)
meta = dict(stations=dict(names=['Davis', 'Porter', 'Ball Square'], pts=[[round((s.x - X0) * 10), round((s.y - Y0) * 10)] for s in st_pts]),
            uses=[desc.get(c, c) for c in uses], origin=[X0, Y0], crs='EPSG:26986')
json.dump(dict(meta=meta, lots=lots), open(os.path.join(ROOT, 'lots.json'), 'w'), separators=(',', ':'))

# ---------- buildings ----------
ltree_idx = {k: v for k, v in loc_index.items()}
out, largest = [], {}
bld = bld[bld.geometry.notna()]
rows = []
for g in bld.geometry:
    for p in parts(g):
        rp = p.representative_point()
        lot = -1
        for j in tree.query(rp):
            if geoms[j].contains(rp): lot = ltree_idx.get(int(j), -1); break
        if lot < 0 and not any(geoms[j].distance(rp) < 60 for j in tree.query(rp.buffer(60))): continue
        rows.append((lot, p))
        if lot >= 0 and p.area > largest.get(lot, (0,))[0]: largest[lot] = (p.area, len(rows) - 1)
main_ids = {v[1] for v in largest.values()}
for k, (lot, p) in enumerate(rows):
    h = lots[lot].get('h') if lot >= 0 else None
    st = (h if h else 2) if k in main_ids else 1
    ring = list(p.exterior.coords)[:-1]
    out.append([lot, st, enc(ring)])
json.dump(out, open(os.path.join(ROOT, 'bld.json'), 'w'), separators=(',', ':'))
el = [L for L in lots if L['e']]
print('lots', len(lots), 'eligible', len(el), '6-story', sum(1 for L in el if L['t'] == 1), '4-story', sum(1 for L in el if L['t'] == 2),
      'with plan', sum(1 for L in el if 'pl' in L), 'buildings', len(out))
