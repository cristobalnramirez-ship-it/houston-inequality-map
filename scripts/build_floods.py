"""
Build a county FEMA flood-zone layer (default: Harris County -> data/environment/flood_zones.geojson).

Source: FEMA National Flood Hazard Layer, Flood Hazard Zones (S_FLD_HAZ_AR),
https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28
Kept: the 1% annual-chance zones (Special Flood Hazard Areas: A, AE, AH, AO, V, VE) and the
0.2% annual-chance zone (shaded X). Unshaded X ("minimal hazard") is left out.

Usage:
  python build_floods.py                       # query FEMA for the whole county (DFIRM 48201C)
  python build_floods.py nfhl_harris.geojson   # or build from a saved query result
  python build_floods.py --dfirm 48061C --county Cameron --out ../data/environment/flood_zones.geojson   # another county

Geometry is generalized to about 20 m (FEMA's maxAllowableOffset 0.0002 degrees), repaired,
and adjacent pieces of the same zone are merged. For any single address, use the official map:
https://msc.fema.gov/portal/home

Requires: shapely
"""

import argparse
import json
import os
import time
import urllib.parse
import urllib.request

from shapely import make_valid, set_precision
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'environment', 'flood_zones.geojson')
URL = 'https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query'
WHERE = "DFIRM_ID='{dfirm}' AND (SFHA_TF='T' OR ZONE_SUBTY='0.2 PCT ANNUAL CHANCE FLOOD HAZARD')"

ZONES = {
    'A': ('high', '1% annual chance ("100-year") flood zone; no base flood elevation determined.'),
    'AE': ('high', '1% annual chance ("100-year") flood zone with base flood elevations.'),
    'AH': ('high', '1% annual chance shallow flooding (ponding), 1–3 feet deep.'),
    'AO': ('high', '1% annual chance shallow flooding (sheet flow), 1–3 feet deep.'),
    'V': ('coastal', '1% annual chance coastal flooding with wave action.'),
    'VE': ('coastal', '1% annual chance coastal flooding with wave action and base flood elevations.'),
    'X': ('moderate', '0.2% annual chance ("500-year") flood zone.'),
}


def fetch(dfirm):
    feats, offset = [], 0
    while True:
        q = urllib.parse.urlencode({'where': WHERE.format(dfirm=dfirm), 'outFields': 'FLD_ZONE,ZONE_SUBTY,SFHA_TF', 'returnGeometry': 'true',
                                    'outSR': '4326', 'maxAllowableOffset': '0.0002', 'geometryPrecision': '5',
                                    'orderByFields': 'OBJECTID', 'resultOffset': offset, 'resultRecordCount': 500,
                                    'f': 'geojson'})
        req = urllib.request.Request(URL + '?' + q, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=120) as r:
            page = json.loads(r.read())
        got = page.get('features', [])
        feats.extend(got)
        print(f'  {len(feats)} features')
        if len(got) < 500 and not page.get('exceededTransferLimit'):
            return feats
        offset += len(got)
        time.sleep(0.3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('saved', nargs='?', help='a saved FEMA query result (GeoJSON); omit to query FEMA')
    ap.add_argument('--dfirm', default='48201C', help='FEMA flood map ID for the county (Harris 48201C, Cameron 48061C)')
    ap.add_argument('--county', default='Harris')
    ap.add_argument('--out', default=OUT)
    args = ap.parse_args()
    if args.saved:
        with open(args.saved, encoding='utf-8') as f:
            raw = json.load(f)['features']
    else:
        raw = fetch(args.dfirm)

    by_zone = {}
    for ft in raw:
        p, g = ft.get('properties') or {}, ft.get('geometry')
        zone = (p.get('FLD_ZONE') or '').strip()
        if not g or zone not in ZONES:
            continue
        if zone == 'X' and p.get('ZONE_SUBTY') != '0.2 PCT ANNUAL CHANCE FLOOD HAZARD':
            continue
        try:
            geom = shape(g).buffer(0)
        except Exception:
            continue
        if not geom.is_empty:
            by_zone.setdefault(zone, []).append(geom)

    out = []
    for zone, geoms in by_zone.items():
        merged = unary_union(geoms).simplify(0.00005, preserve_topology=True)
        merged = make_valid(set_precision(merged, 1e-5))      # snap to a 5-decimal grid, then repair
        parts = [g for g in getattr(merged, 'geoms', [merged]) if isinstance(g, (Polygon, MultiPolygon))]
        parts = [q for g in parts for q in getattr(g, 'geoms', [g])]
        for part in parts:
            if part.area < 2e-7:          # under ~2,000 m² — slivers left by generalization
                continue
            risk, desc = ZONES[zone]
            gj = json.loads(json.dumps(mapping(part)), parse_float=lambda x: round(float(x), 5))
            out.append({'type': 'Feature', 'geometry': gj,
                        'properties': {'zone': zone, 'flood_risk': risk, 'zone_description': desc, 'sfha': zone != 'X'}})
    # Draw the 0.2% zone first so the 1% zones sit on top of it
    out.sort(key=lambda f: 0 if f['properties']['zone'] == 'X' else 1)
    meta = {'source': f'FEMA National Flood Hazard Layer (S_FLD_HAZ_AR), {args.county} County DFIRM {args.dfirm}',
            'source_url': 'https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28',
            'kept': '1% annual-chance zones (SFHA) and the 0.2% annual-chance zone', 'generalized_to_m': 20}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'metadata': meta, 'features': out}, f, separators=(',', ':'))
    print(f'{len(out)} polygons ({len(raw)} FEMA features in); {os.path.getsize(args.out) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
