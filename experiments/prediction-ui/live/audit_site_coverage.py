from pathlib import Path
import pandas as pd
import json
H=Path(__file__).resolve().parent/'seeds'
dates=['2025-08-13','2025-08-25','2025-08-26','2025-08-31']
frames={}
for name,file in [('lightning','lightning_ranges6_learning.parquet'),('rain','rain_horizons_learning.parquet'),('rain30','rain30_learning_labels.parquet')]:
    d=pd.read_parquet(H/file)
    print(name, list(d.columns), flush=True)
    if not {'STN','time'}.issubset(d.columns):
        print('Missing expected keys:',name,flush=True)
        continue
    d['STN']=pd.to_numeric(d.STN,errors='coerce')
    d['time']=pd.to_datetime(d.time)
    frames[name]=d[d.STN.isin([119,133]) & d.time.dt.strftime('%Y-%m-%d').isin(dates)]
rows=[]
for st in [119,133]:
    for date in dates:
        row={'station':st,'date':date}
        keys=[]
        for name,d in frames.items():
            s=d[(d.STN==st)&(d.time.dt.strftime('%Y-%m-%d')==date)]
            cols=[c for c in s if c.startswith('y6_') or c.startswith('mm_')]
            if name=='rain30': cols=[c for c in s if c not in ['STN','time']]
            row[name]={'rows':len(s),'labels':{c:{'valid':int(s[c].notna().sum()),'positive':int((pd.to_numeric(s[c],errors='coerce')>0).sum())} for c in cols}}
            keys.append(set(s.time))
        row['common_timestamps']=len(set.intersection(*keys)) if len(keys)==3 else None
        rows.append(row)
out=Path('evaluation-output');out.mkdir(exist_ok=True)
(out/'site-coverage.json').write_text(json.dumps(rows,indent=2))
print(json.dumps(rows,indent=2))
