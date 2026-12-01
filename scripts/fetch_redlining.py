"""
Build Houston's HOLC redlining layer from Mapping Inequality's original area boundaries.

Source: Digital Scholarship Lab, University of Richmond — Mapping Inequality
(Robert K. Nelson, LaDale Winling, et al.), national GeoJSON of georeferenced HOLC areas:
https://dsl.richmond.edu/panorama/redlining/static/mappinginequality.json
License: CC BY-NC — credit Mapping Inequality wherever the layer is shown.

These are the HOLC surveyors' boundaries as drawn on the 1937 map. An earlier version rebuilt
the areas from the census-tract crosswalk, whose edges follow 2010 tract lines instead.

Usage:  python fetch_redlining.py [path/to/mappinginequality.json]
        (downloads the file if no path is given)
"""

import json
import os
import sys
import urllib.request

OUTPUT_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'redlining', 'houston_holc.geojson')
URL = "https://dsl.richmond.edu/panorama/redlining/static/mappinginequality.json"


def rnd(c, nd=6):
    if isinstance(c[0], (int, float)):
        return [round(c[0], nd), round(c[1], nd)]
    return [rnd(x, nd) for x in c]


def main():
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding='utf-8') as f:
            data = json.load(f)
    else:
        print(f"Downloading {URL} ...")
        with urllib.request.urlopen(urllib.request.Request(URL, headers={'User-Agent': 'Mozilla/5.0'}), timeout=300) as r:
            data = json.loads(r.read())

    out = []
    for ft in data['features']:
        p = ft['properties']
        if p.get('city') != 'Houston' or p.get('state') != 'TX' or not ft.get('geometry'):
            continue
        g = (p.get('grade') or '').strip()
        g = g if g in ('A', 'B', 'C', 'D') else None
        props = {'area_id': p.get('area_id'), 'city': 'Houston', 'state': 'TX', 'city_survey': p.get('city_survey'),
                 'cat': p.get('category'), 'grade': g, 'label': (p.get('label') or '').strip() or None,
                 'res': p.get('residential'), 'com': p.get('commercial'), 'ind': p.get('industrial'), 'holc_grade': g}
        out.append({'type': 'Feature', 'properties': props,
                    'geometry': {'type': ft['geometry']['type'], 'coordinates': rnd(ft['geometry']['coordinates'])}})
    out.sort(key=lambda f: f['properties']['area_id'])
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'features': out}, f)
    print(f"Saved {len(out)} HOLC areas to {OUTPUT_FILE}")


if __name__ == '__main__':
    main()
