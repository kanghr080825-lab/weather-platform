"""Append-only forecast history, separate from observations."""
import datetime as dt
import json
import math
import re
import sqlite3

def utc(value):
    t = dt.datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone(dt.timedelta(hours=9)))
    return t.astimezone(dt.timezone.utc).isoformat()

def save(path, request, result):
    if result.get('status') != 'success':
        raise ValueError('Only successful forecasts may be stored')
    path.parent.mkdir(parents=True, exist_ok=True)
    issued = utc(result['calculated_at'])
    origin = utc(result['prediction_time'])
    run = str(request['id'])
    version = str(result['model_version'])
    extension = result.get('extension_version')
    rows = []
    for station, forecast in result['forecasts'].items():
        for key, value in forecast.items():
            rain = re.fullmatch(r'rain_probability_(\d+)m', key)
            lightning = re.fullmatch(r'probability_(\d+)m_(0_30km|30_50km|within50km)', key)
            if not (rain or lightning):
                continue
            minutes = int((rain or lightning)[1])
            kind, band = ('rain','station') if rain else ('lightning',lightning[2])
            amount = forecast.get(f'rain_amount_mm_{minutes}m') if rain else None
            occurrence = forecast.get(f'rain_occurrence_{minutes}m' if rain else f'occurrence_{minutes}m_{band}')
            probability = float(value)
            if not math.isfinite(probability) or not 0 <= probability <= 1:
                raise ValueError('Invalid probability')
            if amount is not None and (not math.isfinite(float(amount)) or float(amount)<0):
                raise ValueError('Invalid rain amount')
            end = (dt.datetime.fromisoformat(origin)+dt.timedelta(minutes=minutes)).isoformat()
            rows.append((run,str(station),kind,band,minutes,origin,end,probability,amount,None if occurrence is None else int(occurrence)))
    if not rows:
        raise ValueError('No forecast rows')
    with sqlite3.connect(path) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript("""
        CREATE TABLE IF NOT EXISTS model_versions(version TEXT PRIMARY KEY, extension_version TEXT, metadata_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prediction_runs(run_id TEXT PRIMARY KEY, issued_at TEXT NOT NULL, origin_at TEXT NOT NULL, model_version TEXT NOT NULL REFERENCES model_versions(version), extension_version TEXT, status TEXT NOT NULL, duration_seconds REAL);
        CREATE TABLE IF NOT EXISTS forecast_history(id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES prediction_runs(run_id), station_code TEXT NOT NULL, kind TEXT NOT NULL, distance_band TEXT NOT NULL, horizon_minutes INTEGER NOT NULL, window_start TEXT NOT NULL, window_end TEXT NOT NULL, probability REAL NOT NULL CHECK(probability BETWEEN 0 AND 1), rain_mm REAL, occurrence INTEGER, UNIQUE(run_id,station_code,kind,distance_band,horizon_minutes));
        CREATE INDEX IF NOT EXISTS forecast_window_idx ON forecast_history(station_code,kind,window_end);
        CREATE TABLE IF NOT EXISTS prediction_validation(forecast_id INTEGER PRIMARY KEY REFERENCES forecast_history(id), status TEXT NOT NULL DEFAULT 'pending', actual_rain_mm REAL, actual_occurrence INTEGER, verified_at TEXT, source TEXT, brier_error REAL, absolute_error_mm REAL);
        """)
        db.execute('INSERT OR IGNORE INTO model_versions VALUES(?,?,?)',(version,extension,json.dumps({'extension_version':extension})))
        db.execute('INSERT OR IGNORE INTO prediction_runs VALUES(?,?,?,?,?,?,?)',(run,issued,origin,version,extension,'success',None))
        db.executemany('INSERT OR IGNORE INTO forecast_history(run_id,station_code,kind,distance_band,horizon_minutes,window_start,window_end,probability,rain_mm,occurrence) VALUES(?,?,?,?,?,?,?,?,?,?)',rows)
        db.execute("INSERT OR IGNORE INTO prediction_validation(forecast_id) SELECT id FROM forecast_history WHERE run_id=?",(run,))
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':
            raise RuntimeError('Prediction database integrity check failed')
        return {'run_rows':db.execute('SELECT COUNT(*) FROM forecast_history WHERE run_id=?',(run,)).fetchone()[0],'total_rows':db.execute('SELECT COUNT(*) FROM forecast_history').fetchone()[0]}
