"""Independent replay of downloaded test predictions and exact airport truth."""
from pathlib import Path
import argparse,json,gzip,csv,hashlib
import numpy as np
import pandas as pd

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--results',type=Path,required=True);ap.add_argument('--inputs',type=Path,required=True);a=ap.parse_args();p=a.results
 cfg=json.loads((p/'selected_config.json').read_text(encoding='utf-8'));candidates=json.loads((p/'validation_candidates.json').read_text(encoding='utf-8'))
 valid=[c for c in candidates if c['feasible']];best=min(valid,key=lambda c:(c['mean_selection_danger_FAR'],-np.mean([c['horizons'][str(h)]['danger']['CSI'] for h in [30,60,120,180]]),c['multiplier']))
 assert best['name']==cfg['selected']['name'];assert cfg['runtime']['device']=='cuda'
 z=np.load(a.inputs/'summer_2025.npz');known=z['known'];ac=z['airport_counts'];origins=np.array([i for i in np.arange(6,len(known)-18+1,6) if known[i-6:i+18].all()]);truth={}
 for i in origins:
  time=str(pd.Timestamp('2025-06-01')+pd.Timedelta(minutes=int(i)*10))
  for h in [30,60,120,180]:
   y=ac[i:i+h//10].sum(0)>0
   for j,airport in enumerate(cfg['manifest']['airports']):truth[time,str(airport['id']),h]=int(y[j])
 perf=pd.read_csv(p/'performance.csv');checks=0;airport_metrics=[]
 for name,group in perf.groupby('candidate',sort=False):
  df=pd.read_csv(p/f'test_predictions_{name}.csv.gz',dtype={'airport_id':str});assert len(df)==len(truth);assert not df.duplicated(['time','airport_id','minutes']).any()
  assert df.probability.between(0,1).all()
  for r in df.itertuples():assert r.actual==truth[r.time,r.airport_id,r.minutes]
  for row in group.itertuples():
   d=df[df.minutes==row.minutes];pred=d.probability.to_numpy()>=row.threshold;y=d.actual.to_numpy().astype(bool)
   c=dict(TP=int((pred&y).sum()),FP=int((pred&~y).sum()),FN=int((~pred&y).sum()),TN=int((~pred&~y).sum()))
   for key,v in c.items():assert v==getattr(row,key),(name,row.minutes,row.stage,key)
   tp,fp,fn=c['TP'],c['FP'],c['FN']
   for key,v in dict(POD=tp/(tp+fn),FAR=fp/(tp+fp),CSI=tp/(tp+fp+fn)).items():assert abs(v-getattr(row,key))<1e-12
   checks+=1
   if name==best['name']:
    for airport_id,q in d.groupby('airport_id'):
     pred=q.probability.to_numpy()>=row.threshold;y=q.actual.to_numpy().astype(bool);tp=int((pred&y).sum());fp=int((pred&~y).sum());fn=int((~pred&y).sum())
     airport_metrics.append(dict(airport_id=airport_id,minutes=row.minutes,stage=row.stage,N=len(q),TP=tp,FP=fp,FN=fn,POD=tp/(tp+fn) if tp+fn else None,FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn) if tp+fp+fn else None))
 pd.DataFrame(airport_metrics).to_csv(p/'airport_performance.csv',index=False,encoding='utf-8-sig')
 result=dict(all_passed=True,selection_replayed_from_validation_only=True,raw_airport_truth_replayed=True,confusion_matrices_verified=checks,actual_gpu=cfg['runtime'],test_origins=len(origins),test_airport_horizon_cases=len(truth),selected=best['name'])
 (p/'independent_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))

if __name__=='__main__':main()
