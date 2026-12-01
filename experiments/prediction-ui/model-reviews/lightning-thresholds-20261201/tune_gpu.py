"""Exhaustive threshold hyperparameter tuning. CUDA required for production run."""
from pathlib import Path
import argparse,csv,gzip,json,hashlib,platform,time
import numpy as np
import torch

TARGETS=[.90,.95,.97,.98,.99,1.0]

def measure(y,p,th):
 a=p>=th;y=y.astype(bool)
 tp=int((y&a).sum());fp=int((~y&a).sum());fn=int((y&~a).sum());tn=int((~y&~a).sum())
 return dict(N=len(y),positive=int(y.sum()),TP=tp,FP=fp,FN=fn,TN=tn,
  POD=tp/(tp+fn),FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn))

def search(y,p,device):
 score=torch.tensor(p,dtype=torch.float64,device=device)
 truth=torch.tensor(y,dtype=torch.int64,device=device)
 score,idx=torch.sort(score,descending=True,stable=True);truth=truth[idx]
 tp=torch.cumsum(truth,0);fp=torch.cumsum(1-truth,0)
 end=torch.cat([score[:-1]!=score[1:],torch.tensor([True],device=device)])
 thresholds=score[end];tp=tp[end];fp=fp[end];pos=truth.sum()
 table=torch.stack([thresholds,tp.double(),fp.double(),tp.double()/pos,
   fp.double()/(tp+fp),tp.double()/(pos+fp)],1).cpu().numpy()
 return [dict(threshold=float(a),TP=int(b),FP=int(c),POD=float(d),FAR=float(e),CSI=float(f)) for a,b,c,d,e,f in table]

def choose(curve,target,above=-1):
 feasible=[r for r in curve if r['POD']+1e-12>=target and r['threshold']>above]
 if not feasible:raise ValueError('Distinct stage threshold infeasible for policy')
 # Safety is enforced first by recall floor; minimize false-alarm ratio among feasible candidates.
 return min(feasible,key=lambda r:(r['FAR'],-r['CSI'],-r['POD'],r['FP'],-r['threshold']))

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True)
 ap.add_argument('--output',type=Path,required=True);ap.add_argument('--identity',type=Path,required=True)
 ap.add_argument('--device',choices=['cuda','cpu'],default='cuda')
 args=ap.parse_args();started=time.perf_counter()
 if args.device=='cuda' and not torch.cuda.is_available():
  raise RuntimeError('GPU unavailable. Select GPU runtime; this run does not silently fall back to CPU.')
 device=torch.device(args.device);args.output.mkdir(parents=True,exist_ok=True)
 with gzip.open(args.input,'rt',encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
 identity=json.loads(args.identity.read_text(encoding='utf-8'))
 assert hashlib.sha256(args.input.read_bytes()).hexdigest()==identity['input_sha256']
 key=[(r['minutes'],r['STN'],r['time']) for r in rows];assert len(key)==len(set(key))
 val_dates=sorted({r['time'][:10] for r in rows if r['split']=='validation'})
 test_dates=sorted({r['time'][:10] for r in rows if r['split']=='test'})
 assert not set(val_dates)&set(test_dates)
 settings={};report=[];frontier=[];allcurves=[];daily=[]
 for h in [30,60,120,180]:
  sets={}
  for split in ['validation','test']:
   sub=[r for r in rows if int(r['minutes'])==h and r['split']==split]
   y=np.array([int(float(r['actual'])) for r in sub]);p=np.array([.75*float(r['unet'])+.25*float(r['ensemble']) for r in sub])
   assert np.isfinite(p).all() and ((p>=0)&(p<=1)).all() and np.isin(y,[0,1]).all()
   sets[split]=(sub,y,p)
  sub,y,p=sets['validation'];curve=search(y,p,device)
  # Independently verify each cumulative CUDA curve count with CPU sort before selection.
  order=np.argsort(-p,kind='stable');s=p[order];ends=np.r_[s[:-1]!=s[1:],True]
  assert np.array_equal(np.cumsum(y[order])[ends],np.array([c['TP'] for c in curve]))
  assert np.array_equal(np.cumsum(1-y[order])[ends],np.array([c['FP'] for c in curve]))
  caution=choose(curve,.98);danger=choose(curve,.95,above=caution['threshold'])
  settings[str(h)]=dict(caution=caution['threshold'],danger=danger['threshold'],
    validation_caution=caution,validation_danger=danger,
    checkpoint='artifacts/unet_heads5.pt' if h==180 else 'artifacts/unet_heads4.pt',
    head_index={30:0,60:1,120:2,180:3}[h])
  for target in TARGETS:frontier.append(dict(minutes=h,target_POD=target,**choose(curve,target)))
  for c in curve:allcurves.append(dict(minutes=h,**c))
  for stage,selected in [('주의 이상',caution),('위험',danger)]:
   th=selected['threshold'];_,ty,pt=sets['test']
   report.append(dict(minutes=h,stage=stage,threshold=th,**measure(ty,pt,th)))
   for split,(rr,yy,pp) in sets.items():
    for day in sorted({r['time'][:10] for r in rr}):
     m=np.array([r['time'].startswith(day) for r in rr])
     if yy[m].sum():daily.append(dict(minutes=h,stage=stage,split=split,date=day,**measure(yy[m],pp[m],th)))
   check=measure(y,p,th)
   assert check['TP']==selected['TP'] and check['FP']==selected['FP']
  print('HORIZON_DONE',h,flush=True)
 if device.type=='cuda':torch.cuda.synchronize()
 runtime=dict(device=str(device),gpu_name=torch.cuda.get_device_name(0) if device.type=='cuda' else None,
  torch=str(torch.__version__),python=platform.python_version(),seconds=time.perf_counter()-started,
  cuda_curve_cpu_counts_verified=True,validation_only_selection=True,
  cuda_version=torch.version.cuda,method=f'torch.float64 {device.type} exact sort+cumsum at every distinct probability breakpoint')
 config=dict(schema_version=1,version='lightning-unet75-gpu-20261201-v1',
  blend=dict(unet=.75,ensemble=.25),horizons=settings,identity=identity,
  policy=dict(caution_min_validation_POD=.98,danger_min_validation_POD=.95,
    objective='minimize validation FAR subject to POD floor; tie-break higher CSI, higher POD, fewer FP',
    fixed_weights=True,validation_only=True),
  runtime=runtime,validation_dates=val_dates,test_dates=test_dates,
  status='retrospective_candidate_not_airport_validated',comparator='>=',
  note='U-Net retrained checkpoint; 120m legacy HistGB extension; 180m legacy retrained comparator. Repeatedly inspected four-day test is retrospective, not fresh external validation.')
 for name,obj in [('thresholds.json',config),('gpu_execution.json',runtime)]:
  (args.output/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
 for name,records in [('performance.csv',report),('validation_frontier.csv',frontier),('validation_curve.csv',allcurves),('per_day.csv',daily)]:
  with (args.output/name).open('w',newline='',encoding='utf-8-sig') as f:
   w=csv.DictWriter(f,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
 print('GPU_TUNING_RESULT='+json.dumps(dict(config=config,performance=report),ensure_ascii=False),flush=True)

if __name__=='__main__':main()
