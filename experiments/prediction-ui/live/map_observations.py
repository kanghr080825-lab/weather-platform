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
    return 125.4 <= lon <= 131.9 and 33 <= lat <= 38.6


def layer(events, surface, station_coordinates, origin, rain_status='available'):
    start = origin-dt.timedelta(hours=1)
    flashes = [{'time': when.isoformat(), 'longitude': float(lon), 'latitude': float(lat)}
               for when, lon, lat in events if start < when <= origin and in_map(lon, lat)]
    total = len(flashes)
    if len(flashes) > 400:
        flashes = [flashes[int(i)] for i in np.linspace(0, len(flashes)-1, 400)]
    current = surface[surface.time == pd.Timestamp(origin).tz_localize(None)]
    rain = []
    for row in current.itertuples():
        position = station_coordinates.get(int(row.STN))
        if position and np.isfinite(row.RN) and row.RN >= .1 and in_map(position['longitude'], position['latitude']):
            rain.append({'station': int(row.STN), **position, 'amount_mm': float(row.RN), 'time': origin.isoformat()})
    return {'reference_time': origin.isoformat(), 'window_start': start.isoformat(), 'lightning': flashes,
            'lightning_total_in_view': total, 'lightning_displayed': len(flashes), 'rain': rain,
            'rain_status': rain_status, 'kind': 'observations_not_future_locations', 'event_types': 'all source lightning event types'}
# END: jeraldinekr-max observed lightning and rain map layer
