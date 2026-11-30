"""
Build the toxic-release layer from EPA Toxics Release Inventory (TRI) Basic Data Files.

Input:  one TRI Basic Data File (CSV), e.g. Texas 2024:
        https://data.epa.gov/efservice/downloads/tri/mv_tri_basic_download/2024_TX/csv
        (one row per facility x chemical; see https://www.epa.gov/toxics-release-inventory-tri-program/tri-basic-data-files-calendar-years-1987-present)
Output: data/environment/tri_sites.geojson, one point per facility in the county.

Per facility:
  air_lb             on-site air releases (fugitive + stack), pounds
  carcinogen_air_lb  the part of air_lb from chemicals TRI flags as OSHA carcinogens
  total_lb           total releases (on-site plus transfers off-site for disposal), pounds
  n_chemicals        chemicals reported
  top_chemicals      up to three chemicals with the largest air releases
  dioxin_g           dioxin and dioxin-like compounds, which TRI reports in grams, kept separate

Usage:
  python build_tri.py --csv tri_2024_tx.csv --county HARRIS --out ../data/environment/tri_sites.geojson

TRI covers facilities in listed industries above employee and chemical-use thresholds, and it
reports releases, not exposure or health risk.
"""

import argparse
import csv
import json
import os
from collections import defaultdict


def num(v):
    try:
        return float(v) if v not in ('', None) else 0.0
    except ValueError:
        return 0.0


def short(name):
    """'Sulfuric acid (acid aerosols including mists, ...)' -> 'Sulfuric acid'; keeps short qualifiers."""
    n = name.title() if name.isupper() else name
    if ' (' in n and len(n.split(' (', 1)[1]) > 25:
        n = n.split(' (', 1)[0]
    return n


def col(header, name):
    """Basic Data File headers are numbered ('51. 5.1 - FUGITIVE AIR'); match on the part after the number."""
    for i, h in enumerate(header):
        if h.split('. ', 1)[-1].strip().upper() == name:
            return i
    raise SystemExit(f'column not found: {name}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv', required=True)
    ap.add_argument('--county', required=True, help='county name as TRI writes it, e.g. HARRIS')
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    with open(args.csv, encoding='utf-8-sig', errors='replace', newline='') as f:
        r = csv.reader(f)
        h = next(r)
        c = {k: col(h, k) for k in ['YEAR', 'TRIFD', 'FACILITY NAME', 'STREET ADDRESS', 'CITY', 'COUNTY', 'ZIP',
                                     'LATITUDE', 'LONGITUDE', 'STANDARD PARENT CO NAME', 'INDUSTRY SECTOR',
                                     'CHEMICAL', 'CARCINOGEN', 'UNIT OF MEASURE', '5.1 - FUGITIVE AIR',
                                     '5.2 - STACK AIR', 'TOTAL RELEASES']}
        fac = {}
        chem_air = defaultdict(lambda: defaultdict(float))
        years = set()
        for row in r:
            if row[c['COUNTY']].strip().upper() != args.county.upper():
                continue
            years.add(row[c['YEAR']])
            fid = row[c['TRIFD']]
            d = fac.setdefault(fid, {
                'tri_facility_id': fid, 'facility_name': row[c['FACILITY NAME']].strip(),
                'address': f"{row[c['STREET ADDRESS']].strip()}, {row[c['CITY']].strip().title()} {row[c['ZIP']].strip()}",
                'parent': row[c['STANDARD PARENT CO NAME']].strip() or None,
                'industry': row[c['INDUSTRY SECTOR']].strip() or None,
                'lat': num(row[c['LATITUDE']]), 'lon': num(row[c['LONGITUDE']]),
                'air_lb': 0.0, 'carcinogen_air_lb': 0.0, 'total_lb': 0.0, 'dioxin_g': 0.0, 'chems': set()})
            air = num(row[c['5.1 - FUGITIVE AIR']]) + num(row[c['5.2 - STACK AIR']])
            chem = row[c['CHEMICAL']].strip()
            d['chems'].add(chem)
            if row[c['UNIT OF MEASURE']].strip().lower().startswith('gram'):
                d['dioxin_g'] += num(row[c['TOTAL RELEASES']])
                continue
            d['air_lb'] += air
            d['total_lb'] += num(row[c['TOTAL RELEASES']])
            if row[c['CARCINOGEN']].strip().upper() == 'YES':
                d['carcinogen_air_lb'] += air
            chem_air[fid][chem] += air

    feats = []
    for fid, d in fac.items():
        if not (d['lat'] and d['lon']):
            continue
        top = sorted(((k, v) for k, v in chem_air[fid].items() if v >= 0.5), key=lambda kv: -kv[1])[:3]
        p = {k: d[k] for k in ('tri_facility_id', 'facility_name', 'address', 'parent', 'industry')}
        p.update({'air_lb': round(d['air_lb']), 'carcinogen_air_lb': round(d['carcinogen_air_lb']),
                  'total_lb': round(d['total_lb']), 'n_chemicals': len(d['chems']),
                  'top_chemicals': [[short(k), round(v)] for k, v in top],
                  'dioxin_g': round(d['dioxin_g'], 2) if d['dioxin_g'] else None})
        feats.append({'type': 'Feature', 'properties': p,
                      'geometry': {'type': 'Point', 'coordinates': [round(d['lon'], 5), round(d['lat'], 5)]}})
    feats.sort(key=lambda f: -f['properties']['air_lb'])
    meta = {'source': 'U.S. EPA Toxics Release Inventory, Basic Data File',
            'source_url': 'https://www.epa.gov/toxics-release-inventory-tri-program/tri-basic-data-files-calendar-years-1987-present',
            'year': sorted(years)[-1] if years else None, 'county': args.county.title(), 'facilities': len(feats),
            'county_air_lb': round(sum(f['properties']['air_lb'] for f in feats)),
            'county_carcinogen_air_lb': round(sum(f['properties']['carcinogen_air_lb'] for f in feats)),
            'county_total_lb': round(sum(f['properties']['total_lb'] for f in feats))}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'metadata': meta, 'features': feats}, f)
    print(f"{meta['facilities']} facilities, {meta['year']}; air {meta['county_air_lb']:,} lb "
          f"(carcinogens {meta['county_carcinogen_air_lb']:,}); total releases {meta['county_total_lb']:,} lb")


if __name__ == '__main__':
    main()
