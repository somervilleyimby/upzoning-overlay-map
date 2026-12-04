"""Walking distance (m) from the nearest MBTA entrance of each station, along OSM ways."""
import json, math, heapq, numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree
tr = Transformer.from_crs(4326, 26986, always_xy=True)
import os
d = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'raw', 'osm.json')))
nodes = {e['id']: tr.transform(e['lon'], e['lat']) for e in d['elements'] if e['type'] == 'node' and 'lat' in e}
adj = {}
for w in (e for e in d['elements'] if e['type'] == 'way'):
    ns = [n for n in w['nodes'] if n in nodes]
    for a, b in zip(ns, ns[1:]):
        L = math.dist(nodes[a], nodes[b]); adj.setdefault(a, []).append((b, L)); adj.setdefault(b, []).append((a, L))
ids = list(adj); xy = np.array([nodes[i] for i in ids]); kd = cKDTree(xy)
ENT = {0: [(42.396742, -71.121989), (42.396992, -71.123191)],
       1: [(42.388389, -71.118992), (42.388475, -71.119212), (42.388254, -71.119099), (42.388604, -71.119752), (42.388288, -71.118866)],
       2: [(42.399891, -71.111125), (42.399533, -71.110737)]}
def dijkstra(srcs):
    dist = {}; pq = []
    for p in srcs:
        for k in kd.query(p, k=3)[1]:
            n = ids[k]; d0 = math.dist(p, nodes[n]); heapq.heappush(pq, (d0, n))
    while pq:
        dd, n = heapq.heappop(pq)
        if n in dist: continue
        dist[n] = dd
        if dd > 1400: continue
        for m, L in adj[n]:
            if m not in dist: heapq.heappush(pq, (dd + L, m))
    return dist
def sample(dist):
    """Points every 8 m along every edge reached, with their walking distance."""
    pts, ds = [], []
    seen = set()
    for a, dA in dist.items():
        for b, L in adj[a]:
            if (b, a) in seen: continue
            seen.add((a, b))
            dB = dist.get(b, math.inf)
            (ax, ay), (bx, by) = nodes[a], nodes[b]
            k = max(1, int(L // 8))
            for i in range(k + 1):
                s = L * i / k
                pts.append((ax + (bx - ax) * i / k, ay + (by - ay) * i / k)); ds.append(min(dA + s, dB + L - s))
    return np.array(pts), np.array(ds)
FIELDS = {}
for s, ent in ENT.items():
    srcs = [tr.transform(lon, lat) for lat, lon in ent]
    pts, ds = sample(dijkstra(srcs))
    FIELDS[s] = (cKDTree(pts), ds, srcs)
def walk_to_lot(poly, s, reach=45):
    """Shortest walk from station s to the lot: path distance to a nearby path point plus the gap to the lot."""
    kdp, ds, _ = FIELDS[s]
    c = poly.centroid
    r = math.sqrt(poly.area) * 1.5 + reach
    best = math.inf
    from shapely.geometry import Point
    for i in kdp.query_ball_point((c.x, c.y), r):
        if ds[i] >= best: continue
        g = poly.distance(Point(kdp.data[i]))
        if g <= reach: best = min(best, ds[i] + g)
    return best
