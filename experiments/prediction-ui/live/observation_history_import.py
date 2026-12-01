import json, pathlib, sqlite3
import pandas as pd
from github_store import GitHubStore
from observation_extensions import initialize, features, utc
here=pathlib.Path(__file__).resolve().parent
store=GitHubStore({},'observation-import-output')
path=store.state/'review'/'observations.sqlite3'
assert path.is_file(), 'Existing observation database required'
initialize(path)
with sqlite3.connect(path) as db:
    before=db.execute('SELECT COUNT(*) FROM observations_observation').fetchone()[0]
    for file in sorted((here.parent/'history').glob('*.json')):
        data=json.loads(file.read_text())
        def layers(node):
            if isinstance(node,dict):
                if isinstance(node.get('lightning'),list):
                    yield node
                for v in node.values(): yield from layers(v)
            elif isinstance(node,list):
                for v in node: yield from layers(v)
        n=0
        for layer in layers(data):
            for e in layer['lightning']:
                if not isinstance(e,dict) or not {'time','longitude','latitude'}<=e.keys(): continue
                lon,lat=float(e['longitude']),float(e['latitude'])
                if not (-180<=lon<=180 and -90<=lat<=90): raise ValueError('Invalid coordinates')
                db.execute('INSERT OR IGNORE INTO lightning_events VALUES(?,?,?)',(utc(e['time']),lon,lat))
                n+=1
        print(json.dumps({'file':file.name,'displayed_event_records':n,'coverage_claimed':False}))
for file in sorted((here.parent/'history').glob('*.parquet')):
    frame=pd.read_parquet(file)
    if {'STN','time'}<=set(frame.columns):
        print(json.dumps({'file':file.name,'radar_feature_records':features(path,frame,'historical:'+file.name)}))
    else: print(json.dumps({'file':file.name,'skipped_columns':list(frame.columns)}))
with sqlite3.connect(path) as db:
    assert db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert db.execute('SELECT COUNT(*) FROM observations_observation').fetchone()[0]==before
    print(json.dumps({t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ['observations_observation','lightning_events','lightning_coverage','radar_features','satellite_features','collection_history']}))
store.export_checkpoint()
