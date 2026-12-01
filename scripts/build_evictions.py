"""
Build the Houston eviction-filings layer by census tract (Harris County).

Inputs
  1. Eviction Lab, Eviction Tracking System (ETS), Houston monthly file by 2020 census tract:
       https://evictionlab.org/uploads/houston_monthly.csv   (saved as evictionlab_houston_monthly.csv)
     Columns used: GEOID, month (MM/YYYY), filings_2020 (filings in that month, despite the name),
     filings_avg (average filings in the same calendar month of 2023 and 2024, the ETS's current baseline),
     filings_avg_prepandemic_baseline (the ETS's earlier pre-pandemic baseline, 2012-2015 for Houston;
     the file leaves it at 0 for 2026 rows, so each tract's value for the same calendar month is taken
     from its 2025 rows).
  2. Renter households by tract, Census ACS 2020-2024 table B25003, saved from Census Reporter:
       https://api.censusreporter.org/1.0/data/show/acs2024_5yr?table_ids=B25003&geo_ids=140|05000US48201
     (stored as {"source_url", "fetched", "response"}, file harris_tracts_tenure_acs2024.json)

Output
  data/housing/evictions_tracts.geojson, with tract geometry from data/census/income_2020.geojson.

Window: the 12 months ending with the last month in which at least 90% of the site's filings were placed in a
tract. In 2023-2025 about 2-3% of filings were "sealed" or unplaced each month; from February 2026 the share
jumped to 16-33%, so tract counts after January 2026 would show declines that are only missing locations.
The window and the county totals with and without unplaced cases are written to the metadata.

Measures (over that window):
  filings_12mo      filings in those months
  filing_rate       filings per 100 renter households (left empty where a tract has under 100 renter
                    households, and for special-use tracts 98xx/99xx: parks, airports, water)
  change_vs_2324    % change from the 2023-24 average for the same months  } left empty where the baseline
  change_vs_pre     % change from the 2012-15 average for the same months  } is under 20 filings a year
  monthly           filings per month for the 24 months ending with the window (for the click panel's trend line)

Cases the courts sealed, or that could not be placed in a tract, are not in any tract's count
(the file lists them under GEOID "sealed"), so tract counts are slight undercounts.

Usage
  python build_evictions.py evictionlab_houston_monthly.csv harris_tracts_tenure_acs2024.json
Requires: pandas
"""

import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TRACTS = os.path.join(HERE, '..', 'data', 'census', 'income_2020.geojson')
OUT = os.path.join(HERE, '..', 'data', 'housing', 'evictions_tracts.geojson')
MIN_RENTERS, MIN_BASE, MAX_UNPLACED = 100, 20, 10.0


def main():
    ets_path, tenure_path = sys.argv[1], sys.argv[2]
    d = pd.read_csv(ets_path, dtype={'GEOID': str})
    d = d[d.GEOID.str.startswith('48201', na=False)].copy()
    d['m'] = pd.to_datetime(d.month, format='%m/%Y')
    updated = d.last_updated.dropna().max() if 'last_updated' in d else None
    if pd.isna(updated):
        updated = pd.read_csv(ets_path, usecols=['last_updated']).last_updated.dropna().max()

    # Last complete month: the month before the one the file was updated in.
    last_full = (pd.Timestamp(updated).to_period('M') - 1).to_timestamp()
    allrows = pd.read_csv(ets_path, dtype={'GEOID': str})
    allrows['m'] = pd.to_datetime(allrows.month, format='%m/%Y')
    unplaced = allrows[allrows.GEOID == 'sealed'].groupby('m').filings_2020.sum()
    placed_site = allrows[allrows.GEOID != 'sealed'].groupby('m').filings_2020.sum()
    share = (100 * unplaced / (unplaced + placed_site)).reindex(placed_site.index).fillna(0)
    share = share[share.index <= last_full]
    bad = share[share > MAX_UNPLACED]
    end = (bad.index.min().to_period('M') - 1).to_timestamp() if len(bad) else last_full
    months12 = pd.date_range(end=end, periods=12, freq='MS')
    months24 = pd.date_range(end=end, periods=24, freq='MS')
    after = pd.date_range(start=end + pd.offsets.MonthBegin(1), end=last_full, freq='MS')

    # Pre-pandemic baseline per tract and calendar month, from the 2025 rows (zero in the 2026 rows).
    pre = d[d.m.dt.year == 2025].set_index(['GEOID', d[d.m.dt.year == 2025].m.dt.month]).filings_avg_prepandemic_baseline

    w = d[d.m.isin(months12)].copy()
    w['pre'] = [pre.get((g, m.month), 0) for g, m in zip(w.GEOID, w.m)]
    agg = w.groupby('GEOID').agg(filings=('filings_2020', 'sum'), base=('filings_avg', 'sum'), pre=('pre', 'sum'))
    monthly = d[d.m.isin(months24)].pivot_table(index='GEOID', columns='m', values='filings_2020', aggfunc='sum').reindex(columns=months24).fillna(0)

    with open(tenure_path, encoding='utf-8') as f:
        ten = json.load(f)
    tdata, release = ten['response']['data'], ten['response']['release']

    def renters(t):
        e = (tdata.get('14000US' + t, {}).get('B25003') or {})
        return (e.get('estimate') or {}).get('B25003003'), (e.get('error') or {}).get('B25003003')

    def change(n, b):
        return round(100 * (n - b) / b, 1) if b >= MIN_BASE else None

    with open(TRACTS, encoding='utf-8') as f:
        tracts = json.load(f)

    feats, tot_f, tot_r = [], 0, 0
    for ft in tracts['features']:
        t = ft['properties']['tract_id']
        a = agg.loc[t] if t in agg.index else None
        n = int(a.filings) if a is not None else 0
        r, r_moe = renters(t)
        tot_f += n
        tot_r += r or 0
        props = {
            'tract_id': t, 'name': ft['properties']['name'],
            'filings_12mo': n, 'renter_hh': r, 'renter_hh_moe': r_moe,
            'filing_rate': round(100 * n / r, 1) if r and r >= MIN_RENTERS and t[5:7] not in ('98', '99') else None,
            'base_2324': round(float(a.base), 1) if a is not None else None,
            'base_pre': round(float(a.pre), 1) if a is not None else None,
            'change_vs_2324': change(n, float(a.base)) if a is not None else None,
            'change_vs_pre': change(n, float(a.pre)) if a is not None else None,
            'monthly': [int(v) for v in monthly.loc[t]] if t in monthly.index else None,
        }
        feats.append({'type': 'Feature', 'geometry': ft['geometry'], 'properties': props})

    lab = lambda ts: ts.strftime('%b %Y')
    county = {'filings_12mo': tot_f, 'renter_hh': tot_r,
              'filing_rate': round(100 * tot_f / tot_r, 1),
              'base_2324': round(float(agg.base.sum())), 'base_pre': round(float(agg.pre.sum())),
              'change_vs_2324': round(100 * (tot_f - agg.base.sum()) / agg.base.sum(), 1),
              'change_vs_pre': round(100 * (tot_f - agg.pre.sum()) / agg.pre.sum(), 1)}
    def unp(ms):
        return int(unplaced.reindex(ms).fillna(0).sum())
    county['unplaced_in_window'] = unp(months12)
    county['unplaced_share_in_window'] = round(100 * unp(months12) / (unp(months12) + tot_f), 1)
    if len(after):
        tract_after = int(d[d.m.isin(after)].filings_2020.sum())
        county['after_window'] = {'period': f'{lab(after[0])} – {lab(after[-1])}', 'placed_in_harris_tracts': tract_after,
                                  'unplaced_site_wide': unp(after),
                                  'unplaced_share_by_month': {m.strftime('%Y-%m'): round(float(share.get(m, 0)), 1) for m in after}}
    meta = {
        'source': 'Eviction Lab, Eviction Tracking System (Princeton University), Houston/Harris County',
        'source_url': 'https://evictionlab.org/eviction-tracking/houston-tx/',
        'citation': 'Peter Hepburn, Jacob Haas, Renee Louis, et al. Eviction Tracking System: Version 3.0. Princeton: Princeton University, 2026.',
        'data_updated': str(updated)[:10],
        'period': f'{lab(months12[0])} – {lab(months12[-1])}',
        'monthly_start': months24[0].strftime('%Y-%m'), 'monthly_labels': [lab(m) for m in months24],
        'renters_source': f"U.S. Census Bureau, {release['name']} ({release['years']}), table B25003, via Census Reporter",
        'renters_fetched': ten.get('fetched'),
        'thresholds': {'min_renter_households': MIN_RENTERS, 'min_baseline_filings': MIN_BASE, 'max_unplaced_pct': MAX_UNPLACED},
        'window_rule': 'the 12 months ending with the last month in which at least 90% of filings were placed in a census tract',
        'county': county,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'metadata': meta, 'features': feats}, f, separators=(',', ':'))
    print(json.dumps(meta['county'], indent=1), meta['period'], f'{os.path.getsize(OUT) / 1e6:.2f} MB')


if __name__ == '__main__':
    main()
