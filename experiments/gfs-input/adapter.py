"""Additive point-feature adapter. All times must carry an explicit UTC offset.

No PNG brightness is interpreted as meteorological observations. Radar/satellite
must supply geolocated calibrated numeric features with observed/available times.
"""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd


def utc(value):
    t = pd.Timestamp(value)
    if t.tzinfo is None or pd.isna(t):
        raise ValueError(f"Explicit timezone required: {value}")
    return t.tz_convert('UTC')


def distance(lat, lon, lat2, lon2):
    a, b = np.radians(lat), np.radians(lat2)
    d = np.sin((b-a)/2)**2 + np.cos(a)*np.cos(b)*np.sin(np.radians(np.asarray(lon2)-lon)/2)**2
    return 6371 * 2 * np.arcsin(np.sqrt(np.clip(d, 0, 1)))


# Exact levels: never silently collapse distinct physical fields.
FIELDS = {
    ('cape', 'surface', 0): 'CAPE_surface',
    ('2r', 'heightAboveGround', 2): 'RH_2m',
    ('2t', 'heightAboveGround', 2): 'TMP_2m',
    ('10u', 'heightAboveGround', 10): 'UGRD_10m',
    ('10v', 'heightAboveGround', 10): 'VGRD_10m',
    ('tp', 'surface', 0): 'APCP_surface',
}
for _level in (850, 500):
    for _short, _name in [('r','RH'), ('t','TMP'), ('u','UGRD'), ('v','VGRD')]:
        FIELDS[(_short, 'isobaricInhPa', _level)] = f'{_name}_{_level}hPa'


def decode_grib(path, sites):
    """Read collector sidecar plus ecCodes messages; return long station features.

    Availability is the actual recorded download completion, NOT cycle time + an
    invented delay. Forecast valid time may be in the future; availability may not.
    APCP remains its native interval accumulation (kg/m2 == mm), never a 30m label.
    """
    import eccodes as ec
    path = Path(path)
    meta = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
    cycle, available, valid = map(utc, [meta['cycle_utc'], meta['download_time_utc'], meta['valid_time_utc']])
    if available < cycle or valid != cycle + pd.Timedelta(hours=meta['forecast_hour']):
        raise ValueError('Inconsistent collector metadata')
    if path.stat().st_size != meta['size_bytes']:
        raise ValueError('GRIB size mismatch')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    records, inventory = [], []
    with path.open('rb') as stream:
        while (gid := ec.codes_grib_new_from_file(stream)) is not None:
            try:
                get = lambda k: ec.codes_get(gid, k)
                key = (get('shortName'), get('typeOfLevel'), int(get('level')))
                inventory.append([*key, get('units'), get('stepType'), str(get('stepRange'))])
                if key not in FIELDS:
                    continue
                msg_cycle = utc(pd.to_datetime(str(get('dataDate'))+f"{int(get('dataTime')):04d}", format='%Y%m%d%H%M').tz_localize('UTC'))
                msg_valid = utc(pd.to_datetime(str(get('validityDate'))+f"{int(get('validityTime')):04d}", format='%Y%m%d%H%M').tz_localize('UTC'))
                if msg_cycle != cycle or msg_valid != valid or get('stepUnits') != 1:
                    raise ValueError('GRIB cycle/valid time/step units mismatch')
                apcp = key[0] == 'tp'
                if get('stepType') != ('accum' if apcp else 'instant'):
                    raise ValueError('Unexpected statistical interval')
                unit = get('units')
                expected = 'kg m**-2' if apcp else ('J kg**-1' if key[0]=='cape' else ('%' if key[0] in ('r','2r') else ('K' if key[0] in ('t','2t') else 'm s**-1')))
                if unit != expected:
                    raise ValueError(f'Unexpected units {key}: {unit}')
                lat = ec.codes_get_array(gid, 'latitudes')
                lon = ec.codes_get_array(gid, 'longitudes')
                values = ec.codes_get_array(gid, 'values')
                for site in sites.to_dict('records'):
                    distances = distance(site['latitude'], site['longitude'], lat, lon)
                    i = int(np.argmin(distances))
                    v = float(values[i])
                    if v == get('missingValue') or not np.isfinite(v) or distances[i] > 40:
                        v = np.nan
                    records.append(dict(site_id=str(site['site_id']), feature='gfs_'+FIELDS[key], value=v,
                        latitude=float(lat[i]), longitude=float(lon[i]), cycle=cycle,
                        available_at=available, valid_time=valid, units=unit,
                        interval_start=cycle+pd.Timedelta(hours=int(get('startStep'))),
                        interval_end=valid, source_sha256=digest))
            finally:
                ec.codes_release(gid)
    result = pd.DataFrame(records)
    if not result.empty:
        keys = ['site_id','feature','cycle','valid_time']
        for _, group in result.groupby(keys):
            if len(group[['value','interval_start','interval_end']].drop_duplicates()) > 1:
                raise ValueError('Ambiguous duplicate GRIB field or accumulation interval')
        result = result.drop_duplicates(keys).reset_index(drop=True)
    return result, inventory


def align(anchors, gfs, observations, max_valid_gap_minutes=180):
    """One row per site/decision time. No temporal interpolation across releases.

    observations: source, feature, value, latitude, longitude, observed_at,
    available_at; sources asos/radar/satellite. Nearest point within 5/5/10 km,
    respectively; latest nonfuture observation within 60/15/20 minutes.
    GFS nearest valid time per field, newest available cycle, within 3h; expose
    valid offset and cycle age. Restrict to collector domain to avoid extrapolation.
    """
    required = {'site_id','latitude','longitude','time'}
    if not required <= set(anchors):
        raise ValueError(f'anchors require {required}')
    if anchors.duplicated(['site_id','time']).any():
        raise ValueError('Duplicate anchors')
    gfs = gfs.copy(); observations = observations.copy()
    for col in ('cycle','available_at','valid_time'):
        if not gfs.empty: gfs[col] = gfs[col].map(utc)
    for col in ('observed_at','available_at'):
        if not observations.empty: observations[col] = observations[col].map(utc)
    names = ['gfs_'+v for v in FIELDS.values()]
    obs_names = [] if observations.empty else sorted(set(observations.source+'_'+observations.feature))
    out = []
    for a in anchors.to_dict('records'):
        t = utc(a['time']); row = dict(a, time=t)
        for name in names+obs_names: row[name] = np.nan
        if not gfs.empty and 30 <= a['latitude'] <= 43 and 120 <= a['longitude'] <= 135:
            eligible = gfs[(gfs.site_id.astype(str)==str(a['site_id'])) & (gfs.available_at<=t) & (gfs.cycle<=t) & (gfs.cycle>=t-pd.Timedelta(hours=24))].copy()
            eligible['gap'] = (eligible.valid_time-t).abs()
            eligible = eligible[eligible.gap<=pd.Timedelta(minutes=max_valid_gap_minutes)]
            eligible = eligible.sort_values(['cycle','gap','valid_time'], ascending=[False,True,True]).drop_duplicates('feature')
            for r in eligible.to_dict('records'):
                row[r['feature']] = r['value']
                row[r['feature']+'_valid_offset_min'] = (r['valid_time']-t).total_seconds()/60
                row[r['feature']+'_cycle_age_min'] = (t-r['cycle']).total_seconds()/60
                if r['feature']=='gfs_APCP_surface':
                    row['gfs_APCP_interval_hours'] = (utc(r['interval_end'])-utc(r['interval_start'])).total_seconds()/3600
        if not observations.empty:
            for source, (radius, age) in {'asos':(5,60), 'radar':(5,15), 'satellite':(10,20)}.items():
                o = observations[(observations.source==source)&(observations.available_at<=t)&(observations.observed_at<=t)&(observations.observed_at>=t-pd.Timedelta(minutes=age))].copy()
                o['distance'] = distance(a['latitude'],a['longitude'],o.latitude.to_numpy(),o.longitude.to_numpy())
                o = o[o.distance<=radius].sort_values(['observed_at','distance'],ascending=[False,True]).drop_duplicates('feature')
                for r in o.to_dict('records'):
                    v = float(r['value'])
                    row[source+'_'+r['feature']] = v if np.isfinite(v) and v not in (-999,-9999) else np.nan
        for name in names+obs_names: row[name+'_missing'] = int(pd.isna(row[name]))
        out.append(row)
    return pd.DataFrame(out)


def targets(anchors, intervals):
    """Station interval labels; coverage must tile exactly (t,t+h].

    Input: site_id, kind (rain/lightning), start, end, value, known. Rain value
    is interval mm; lightning value is count within station radius 10km. Unknown
    or overlapping/gapped windows stay NaN. Hourly rain cannot create 30m truth.
    """
    data = intervals.copy()
    if not data.empty:
        data['start'] = data.start.map(utc); data['end'] = data.end.map(utc)
        if (data.end<=data.start).any(): raise ValueError('Invalid label interval')
    out = []
    for a in anchors.to_dict('records'):
        row = dict(a); t = utc(a['time'])
        for kind in ('rain','lightning'):
            for minutes in (30,60):
                name = f'y_{kind}_{minutes}'; row[name] = np.nan
                if data.empty: continue
                end = t+pd.Timedelta(minutes=minutes)
                sub = data[(data.site_id.astype(str)==str(a['site_id'])) & (data.kind==kind) & (data.start>=t) & (data.end<=end)].sort_values('start')
                cursor, total, ok = t, 0., True
                for r in sub.to_dict('records'):
                    if r['start']!=cursor or r['known'] is not True or not np.isfinite(r['value']) or r['value']<0:
                        ok=False; break
                    cursor=r['end']; total+=r['value']
                if ok and cursor==end: row[name]=int(total>0)
        out.append(row)
    return pd.DataFrame(out)
