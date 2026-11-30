import datetime as dt
import pathlib
import tempfile
import json
import pandas as pd
from pipeline import apply_forecasts
from plan1_runtime import load_models
from horizon_extension import apply_extension
from prediction_db import save
import sqlite3

here = pathlib.Path(__file__).resolve().parent
frame = pd.read_parquet(here.parent/'history'/'features-2026-11-24.parquet')
frame = frame[frame.time == frame.time.max()].drop_duplicates('STN').reset_index(drop=True)
assert len(frame)>0
result = {'status':'success','prediction_time':str(frame.time.iloc[0]),'calculated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'model_version':'repository-bundled-replay','forecasts':{str(int(s)):{} for s in frame.STN}}
apply_forecasts(result,frame,*load_models(here))
result=apply_extension(result,frame)
out=pathlib.Path('replay-output')
out.mkdir(exist_ok=True)
path=out/'predictions-replay.sqlite3'
request={'id':'historical-replay-20261124'}
first=save(path,request,result)
second=save(path,request,result)
assert first==second and first['run_rows']>0
with sqlite3.connect(path) as db:
    assert db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert db.execute('SELECT COUNT(*) FROM prediction_validation').fetchone()[0]==first['total_rows']
    print(json.dumps({'replay':True,'stations':len(frame),'origin':result['prediction_time'],'counts':first,'groups':db.execute('SELECT kind,horizon_minutes,COUNT(*) FROM forecast_history GROUP BY kind,horizon_minutes').fetchall()}))
