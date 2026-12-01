"""Observation extensions: no inferred zero events or invented satellite values."""
import sqlite3
import json
import pathlib
import datetime as dt
import math

def utc(v):
    t=dt.datetime.fromisoformat(str(v).replace('Z','+00:00'))
    if t.tzinfo is None: t=t.replace(tzinfo=dt.timezone(dt.timedelta(hours=9)))
    return t.astimezone(dt.timezone.utc).isoformat()

def initialize(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS lightning_events(event_time TEXT NOT NULL, longitude REAL NOT NULL, latitude REAL NOT NULL, PRIMARY KEY(event_time,longitude,latitude));
        CREATE TABLE IF NOT EXISTS lightning_coverage(window_start TEXT NOT NULL, window_end TEXT NOT NULL, source TEXT NOT NULL, event_count INTEGER NOT NULL, PRIMARY KEY(window_start,window_end,source));
        CREATE TABLE IF NOT EXISTS radar_features(station_code TEXT NOT NULL, origin_at TEXT NOT NULL, feature TEXT NOT NULL, value REAL, source TEXT NOT NULL, PRIMARY KEY(station_code,origin_at,feature,source));
        CREATE TABLE IF NOT EXISTS satellite_features(station_code TEXT NOT NULL, observed_at TEXT NOT NULL, product TEXT NOT NULL, feature TEXT NOT NULL, value REAL, PRIMARY KEY(station_code,observed_at,product,feature));
        CREATE TABLE IF NOT EXISTS collection_history(run_id TEXT NOT NULL, source TEXT NOT NULL, request_json TEXT NOT NULL, status TEXT NOT NULL, received_at TEXT, bytes INTEGER, sha256 TEXT, PRIMARY KEY(run_id,source,request_json));
        """)

def features(path, frame, source):
    initialize(path)
    rows=[]
    for r in frame.to_dict('records'):
        for k,v in r.items():
            if k.startswith('echo'):
                value=float(v) if v is not None else None
                rows.append((str(int(r['STN'])),utc(r['time']),k,value if value is not None and math.isfinite(value) else None,source))
    with sqlite3.connect(path) as db:
        db.executemany('INSERT OR IGNORE INTO radar_features VALUES(?,?,?,?,?)',rows)
    return len(rows)

def capture(path,out,ledger,run_id):
    import pandas as pd
    from collect_predict import lightning_events,KST
    initialize(path)
    out=pathlib.Path(out)
    with sqlite3.connect(path) as db:
        for entry in ledger:
            kind=entry['kind']; params=entry['params']
            db.execute('INSERT OR REPLACE INTO collection_history VALUES(?,?,?,?,?,?,?)',(run_id,kind,json.dumps(params,sort_keys=True),'received',utc(entry['received_kst']),entry['bytes'],entry['sha256']))
            if kind!='lightning': continue
            start=dt.datetime.strptime(params['tm1'],'%Y%m%d%H%M').replace(tzinfo=KST)
            end=dt.datetime.strptime(params['tm2'],'%Y%m%d%H%M').replace(tzinfo=KST)
            raw=out/'raw'/f'lightning-{start:%Y%m%d%H%M}.txt'
            if not raw.exists(): continue
            events=lightning_events(raw.read_bytes(),start,end)
            db.executemany('INSERT OR IGNORE INTO lightning_events VALUES(?,?,?)',[(utc(t),lon,lat) for t,lon,lat in events])
            db.execute('INSERT OR REPLACE INTO lightning_coverage VALUES(?,?,?,?)',(utc(start),utc(end),'KMA',len(events)))
    if (out/'features.parquet').exists():
        features(path,pd.read_parquet(out/'features.parquet'),'live-HSR')
