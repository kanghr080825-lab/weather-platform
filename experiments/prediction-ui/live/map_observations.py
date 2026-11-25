# BEGIN: jeraldinekr-max observed lightning and rain map layer
import datetime as dt
import numpy as np
import pandas as pd


def coordinates(payload):
    result = {}
    for line in payload.decode('euc-kr', errors='strict').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        values = line.split()
        if not values[0].isdigit():
            continue
        station, lon, lat = int(values[0]), float(values[1]), float(values[2])
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError('Invalid station coordinates')
        result[station] = {'longitude': lon, 'latitude': lat}
    if not result:
        raise ValueError('Station coordinates unavailable')
    return result


def in_map(lon, lat):
    return 123 <= lon <= 132.5 and 32 <= lat <= 43.5


def layer(events, surface, station_coordinates, origin, rain_status='available', minutes=60, future=False, minute_rain=None):
    start = origin if future else origin-dt.timedelta(minutes=minutes)
    end = origin+dt.timedelta(minutes=minutes) if future else origin
    flashes = [{'time': when.isoformat(), 'longitude': float(lon), 'latitude': float(lat)}
               for when, lon, lat in events if start < when <= end and in_map(lon, lat)]
    total = len(flashes)
    rain = []
    if minutes == 30:
        rain = list(minute_rain or [])
        rain_status = 'partial_minute_coverage' if minute_rain is not None else 'minute_observations_unavailable'
    else:
        expected = pd.date_range(pd.Timestamp(start).tz_localize(None)+pd.Timedelta(hours=1), pd.Timestamp(end).tz_localize(None), freq='h')
        for station, group in surface.groupby('STN'):
            position = station_coordinates.get(int(station))
            if not position or not in_map(position['longitude'], position['latitude']):
                continue
            values = group.set_index('time').RN.reindex(expected).to_numpy()
            if len(values) and np.isfinite(values).all() and (values >= 0).all() and values.sum() >= .1:
                rain.append({'station': int(station), **position, 'amount_mm': round(float(values.sum()), 3), 'time': end.isoformat()})
    return {'reference_time': origin.isoformat(), 'window_start': start.isoformat(), 'lightning': flashes,
            'window_end': end.isoformat(), 'minutes': minutes, 'direction': 'future_observed' if future else 'past_observed',
            'lightning_total_in_view': total, 'lightning_displayed': len(flashes), 'rain': rain,
            'rain_status': rain_status, 'kind': 'observations_not_future_locations', 'event_types': 'all source lightning event types'}


def layers(events, surface, station_coordinates, origin, rain_status='available'):
    return {str(m): layer(events, surface, station_coordinates, origin, rain_status, minutes=m) for m in [30, 60, 120, 240]}
# END: jeraldinekr-max observed lightning and rain map layer
