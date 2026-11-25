# BEGIN: jeraldinekr-max point-in-time ASOS and national sounding features
import datetime as dt
import io
import re
import numpy as np
import pandas as pd

KST = dt.timezone(dt.timedelta(hours=9))


def surface_table(payload):
    text = payload.decode('euc-kr', errors='strict')
    if '#START7777' not in text or '#7777END' not in text:
        raise ValueError('ASOS response incomplete')
    schema = {}
    for line in text.splitlines():
        m = re.match(r'#\s*(\d+)\.\s*(\w+)\s*:', line)
        if m:
            schema[m[2]] = int(m[1])-1
    if not {'TM', 'STN', 'RN', 'IR'}.issubset(schema):
        raise ValueError('ASOS schema missing')
    rows = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        values = line.split()
        if not values[0].isdigit() or len(values) <= max(schema.values()):
            raise ValueError('ASOS row schema mismatch')
        row = {name: values[index] for name, index in schema.items()}
        rows.append(row)
    data = pd.DataFrame(rows)
    if data.empty:
        raise ValueError('ASOS data unavailable')
    for name in data:
        data[name] = pd.to_numeric(data[name], errors='coerce')
    data['time'] = pd.to_datetime(data.TM.astype('int64').astype(str), format='%Y%m%d%H%M')
    if data.duplicated(['STN', 'time']).any():
        raise ValueError('ASOS duplicate station/time')
    data.attrs['IR3_CONFIRMED_DRY'] = bool(re.search(r'3\s*\(\s*무강수\s*\)', text))
    return data


def clean_surface(data):
    d = data.copy().sort_values(['STN', 'time'])
    for name in ['TA', 'TD', 'HM', 'PA', 'PS', 'WS', 'WD', 'CA_TOT', 'CA_MID', 'CH_MIN', 'VS', 'RN', 'RN_DAY', 'RN_INT', 'SS', 'SI', 'PR']:
        if name in d:
            d[name] = d[name].astype('float32')
    for name in ['HM', 'PA', 'PS', 'WS', 'WD', 'CA_TOT', 'CA_MID', 'CH_MIN', 'VS', 'RN_DAY', 'RN_INT', 'SS', 'SI']:
        if name not in d:
            d[name] = np.nan
        d.loc[d[name] < 0, name] = np.nan
    for name in ['TA', 'TD', 'PR']:
        d.loc[d[name].isin([-999, -9999, -99]), name] = np.nan
    # Frozen summer-model convention. Valid winter-9C must not be discarded as a marker.
    for name in ['TA', 'TD']:
        d.loc[d.time.dt.month.between(4, 10)&np.isclose(d[name], -9), name] = np.nan
    for name, invalid in [('PA', d.PA < 800), ('PS', d.PS < 850), ('HM', d.HM > 100), ('WD', d.WD > 36), ('CA_TOT', d.CA_TOT > 10), ('CA_MID', d.CA_MID > 10)]:
        d.loc[invalid, name] = np.nan
    d['RN_source'] = d.RN.copy()
    source_dry = bool(data.attrs.get('IR3_CONFIRMED_DRY', True))
    if source_dry:
        d.loc[(d.RN < 0)&(d.IR == 3), 'RN'] = 0
    d.loc[(d.IR == 4)|(d.RN < 0)|((d.IR == 3)&(d.RN > 0)), 'RN'] = np.nan
    # November-March RN is3-hourly: reconstruct hourly values only from valid same-day totals.
    groups = d.groupby('STN', sort=False)
    previous = groups.RN_DAY.shift(1)
    previous_time = groups.time.shift(1)
    same_hour = (d.time-previous_time == pd.Timedelta(hours=1))&(d.time.dt.normalize() == previous_time.dt.normalize())
    winter = ~d.time.dt.month.between(4, 10)
    delta = d.RN_DAY-previous
    valid_delta = winter&same_hour&d.RN_DAY.notna()&previous.notna()&(delta >= 0)&d.IR.ne(4)
    d.loc[winter, 'RN'] = np.nan
    d.loc[valid_delta, 'RN'] = delta[valid_delta]
    if source_dry:
        d.loc[winter&d.IR.eq(3)&d.RN.isna(), 'RN'] = 0
    d['rain_observed_now'] = np.where(d.RN.notna(), (d.RN >= .1).astype(float), np.nan).astype('float32')
    radians = d.WD*np.pi/18
    d['wind_u'] = -d.WS*np.sin(radians); d['wind_v'] = -d.WS*np.cos(radians)
    d.loc[d.WD == 0, ['wind_u', 'wind_v']] = np.nan
    d['dew_gap'] = d.TA-d.TD
    groups = d.groupby('STN', sort=False)
    for lag in [1, 3, 6]:
        exact = d.time-groups.time.shift(lag) == pd.Timedelta(hours=lag)
        for name in ['TA', 'HM', 'PA', 'RN', 'wind_u', 'wind_v']:
            shifted = groups[name].shift(lag).where(exact)
            d[f'{name}_lag{lag}'] = shifted
            if lag in [1, 3]:
                d[f'{name}_change{lag}'] = d[name]-shifted
    return d


def sounding_features(payload, observed, origin):
    raw = payload.decode('euc-kr', errors='strict')
    if '#START7777' not in raw or '#7777END' not in raw:
        raise ValueError('Sounding response incomplete')
    try:
        a = np.loadtxt(io.StringIO(raw), comments='#', usecols=tuple(range(8)), ndmin=2)
    except ValueError:
        raise ValueError('Sounding schema mismatch') from None
    if a.size == 0 or observed+dt.timedelta(hours=3) > origin or origin-observed > dt.timedelta(hours=15):
        raise ValueError('Sounding unavailable at prediction origin')
    a[:, 2:8][a[:, 2:8] <= -999] = np.nan
    result = {'upper_sites': float(len(np.unique(a[:, 1]))), 'upper_age_hours': (origin-observed).total_seconds()/3600}
    for level in [925, 850, 700, 500, 300]:
        subset = a[np.abs(a[:, 2]-level) < .1]
        for col, name in [(3, 'GH'), (4, 'TA'), (5, 'TD'), (7, 'WS')]:
            v = subset[:, col]; v = v[np.isfinite(v)]
            result[f'upper_{level}_{name}'] = float(np.median(v)) if len(v) else np.nan
    return result


def build_features(frame, surface, sounding, origin):
    from airport_registry import BY_ID
    extra = {}
    timestamp = pd.Timestamp(origin).tz_localize(None)
    current = surface[surface.time == timestamp].set_index('STN')
    source_ids = frame.STN.map(lambda value: BY_ID.get(str(int(value)), {}).get('surface_aux_station', int(value)))
    airport_frame = all(str(int(value)) in BY_ID for value in frame.STN)
    if not airport_frame and not set(source_ids).issubset(current.index):
        raise ValueError('Current ASOS station observation missing')
    if airport_frame:
        extra['surface_aux_available'] = source_ids.isin(current.index).astype(float)
        totals = {}
        for station in set(source_ids):
            value = current.loc[station].get('RN_DAY', np.nan) if station in current.index else np.nan
            if timestamp == timestamp.normalize() and station in current.index:
                value = 0.
            elif not np.isfinite(value) and timestamp.minute == timestamp.second == 0 and 'RN' in surface:
                # Exact hourly, non-overlapping observed intervals from00:00.
                times = pd.date_range(timestamp.normalize()+pd.Timedelta(hours=1), timestamp, freq='h')
                hourly = surface[surface.STN.eq(station)].set_index('time').RN.reindex(times)
                if len(times) and hourly.notna().all() and (hourly >= 0).all():
                    value = float(hourly.sum())
            totals[station] = float(value) if np.isfinite(value) and value >= 0 else np.nan
        extra['observed_day_rain_mm'] = source_ids.map(totals)
    for col in current:
        if col not in ['TM', 'time']:
            extra[col] = source_ids.map(current[col])
    for col, value in sounding.items():
        extra[col] = value
    extra['hour_sin'] = np.sin(2*np.pi*origin.hour/24); extra['hour_cos'] = np.cos(2*np.pi*origin.hour/24)
    extra['season_sin'] = np.sin(2*np.pi*origin.timetuple().tm_yday/366); extra['season_cos'] = np.cos(2*np.pi*origin.timetuple().tm_yday/366)
    return pd.concat([frame.drop(columns=[name for name in extra if name in frame]).copy(), pd.DataFrame(extra, index=frame.index)], axis=1)
# END: jeraldinekr-max point-in-time ASOS and national sounding features
