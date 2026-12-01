import json,time
from pathlib import Path
import numpy as np
import pandas as pd
import joblib
from sklearn.metrics import confusion_matrix,brier_score_loss,roc_auc_score
from pipeline import predict_bundle
from train_lightning_horizons import labels
from horizon_extension import apply_extension
H=Path(__file__).resolve().parent
d=pd.read_parquet(H/'seeds/lightning_ranges6_learning.parquet')
d['time']=pd.to_datetime(d.time)
dates=sorted(d.time.dt.strftime('%Y-%m-%d').unique())
test=d.time.dt.strftime('%Y-%m-%d').isin(dates[10:]).to_numpy()
m=joblib.load(H/'model.joblib')
x=d.loc[test].reset_index(drop=True)
start=time.perf_counter()
p=predict_bundle(m,x)
elapsed=time.perf_counter()-start
rows=[]
for j,target in enumerate(m['target_order']):
    y=x['y6_'+target].to_numpy()
    valid=np.isfinite(y)
    y=y[valid]; q=p[valid,j]
    tn,fp,fn,tp=confusion_matrix(y,q>=m['thresholds'][j],labels=[0,1]).ravel()
    rows.append(dict(target=target,n=len(y),POD=tp/max(1,tp+fn),FAR=fp/max(1,tp+fp),CSI=tp/max(1,tp+fp+fn),F1=2*tp/max(1,2*tp+fp+fn),Brier=brier_score_loss(y,q),AUC=roc_auc_score(y,q) if len(set(y))==2 else None))
report={'model':'repository bundled model','test_dates':dates[10:],'inference_ms_per_row':elapsed*1000/len(x),'metrics':rows,'CPTP_columns':[c for c in d.columns if 'cptp' in c.lower()],'radar_columns':[c for c in d.columns if 'radar' in c.lower() or 'echo' in c.lower()],'limitations':'Previously used case dates; not independent operational validation. CPTP comparison requires matched original values and labels.'}
Path('evaluation-output').mkdir(exist_ok=True)
Path('evaluation-output/lightning-evaluation.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report))
