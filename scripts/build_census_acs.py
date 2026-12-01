"""
Update the Houston tract layers (income, poverty, race and ethnicity) to Census ACS 2020-2024.

Input:  harris_tracts_acs2024.json, saved from the Census Reporter API:
        https://api.census.gov data via https://api.censusreporter.org/1.0/data/show/acs2024_5yr
          ?table_ids=B01003,B19013,B17001,B03002&geo_ids=140|05000US48201
        (stored as {"source_url", "fetched", "response"})
Output: data/census/income_2020.geojson and data/census/race_2020.geojson, rewritten in place.
        Tract geometry (2020 census tracts) is kept from the existing files. The property names
        keep their old "_2020" suffix, which the map's code reads; the values are ACS 2020-24.

Rules: estimates are left empty for tracts under 50 residents and for special-use tracts
(98xx/99xx: parks, airports, water); "No data" otherwise means the Census Bureau suppressed it.

Usage:  python build_census_acs.py path/to/harris_tracts_acs2024.json
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CENSUS = os.path.join(HERE, '..', 'data', 'census')


def main():
    with open(sys.argv[1], encoding='utf-8') as f:
        raw = json.load(f)
    data, release = raw['response']['data'], raw['response']['release']

    def est(t, k):
        return ((data.get('14000US' + t, {}).get(k[:6]) or {}).get('estimate') or {}).get(k)

    def share(n, d):
        return round(100 * n / d, 1) if (n is not None and d) else None

    meta = {'source': f"U.S. Census Bureau, {release['name']} ({release['years']}) via Census Reporter",
            'source_url': raw.get('source_url'), 'fetched': raw.get('fetched'),
            'note': "Property names keep the '_2020' suffix the map reads; values are ACS 2020-24."}

    with open(os.path.join(CENSUS, 'income_2020.geojson'), encoding='utf-8') as f:
        inc = json.load(f)
    with open(os.path.join(CENSUS, 'race_2020.geojson'), encoding='utf-8') as f:
        race = json.load(f)
    race_geom = {ft['properties']['tract_id']: ft['geometry'] for ft in race['features']}

    inc_out, race_out, missing = [], [], 0
    for ft in inc['features']:
        t = ft['properties']['tract_id']
        if '14000US' + t not in data:
            missing += 1
        pop = est(t, 'B01003001')
        ok = (pop or 0) >= 50 and t[5:7] not in ('98', '99')
        pov_univ = est(t, 'B17001001')
        inc_out.append({'type': 'Feature', 'geometry': ft['geometry'], 'properties': {
            'tract_id': t, 'name': ft['properties']['name'],
            'income_2020': est(t, 'B19013001') if ok else None,
            'poverty_rate_2020': share(est(t, 'B17001002'), pov_univ) if ok and (pov_univ or 0) >= 50 else None,
            'population_2020': pop}})

        tot = est(t, 'B03002001')
        groups = {'white': est(t, 'B03002003'), 'black': est(t, 'B03002004'),
                  'hispanic': est(t, 'B03002012'), 'asian': est(t, 'B03002006')}
        pct = {g: share(v, tot) if ok else None for g, v in groups.items()}
        if ok and tot:
            other = max(0.0, 100 - sum(v or 0 for v in pct.values()))
            shares = [v / 100 for v in list(pct.values()) + [other] if v is not None]
            div = round(1 - sum(s * s for s in shares), 2)
            top = max(pct, key=lambda g: pct[g] or 0)
            dom = top if (pct[top] or 0) > 50 else 'diverse'
        else:
            div, dom = None, None
        race_out.append({'type': 'Feature', 'geometry': race_geom.get(t, ft['geometry']), 'properties': {
            'tract_id': t, 'name': ft['properties']['name'],
            'pct_white_2020': pct['white'], 'pct_black_2020': pct['black'], 'pct_hispanic_2020': pct['hispanic'],
            'pct_asian_2020': pct['asian'], 'dominant_group_2020': dom, 'diversity_index_2020': div,
            'population_2020': pop}})

    for name, feats in (('income_2020.geojson', inc_out), ('race_2020.geojson', race_out)):
        with open(os.path.join(CENSUS, name), 'w', encoding='utf-8') as f:
            json.dump({'type': 'FeatureCollection', 'metadata': meta, 'features': feats}, f)
    print(f"{len(inc_out)} tracts updated to {release['name']}; {missing} not in the download; "
          f"income empty for {sum(1 for x in inc_out if x['properties']['income_2020'] is None)}")


if __name__ == '__main__':
    main()
