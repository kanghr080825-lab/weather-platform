from pathlib import Path
import argparse,json,csv,gzip
import pandas as pd,numpy as np

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True);ap.add_argument('--results',type=Path,required=True);a=ap.parse_args()
 labels=pd.read_csv(a.data/'labels.csv',dtype={'airport_id':str});truth=np.load(a.data/'targets.npy')[:,:,2];ep=np.load(a.data/'ensemble_probability.npy');pred=pd.read_csv(a.results/'paired_predictions.csv.gz',dtype={'airport_id':str});perf=pd.read_csv(a.results/'performance.csv');cfg=json.loads((a.results/'config.json').read_text(encoding='utf-8'))
 assert cfg['blend']=={'unet':.75,'ensemble':.25};assert cfg['thresholds']=={'caution':.7,'danger':.8};assert cfg['runtime']['device']=='cuda';assert len(pred)==len(labels)*4
 assert not pred.duplicated(['airport_id','time','minutes']).any();assert np.allclose(pred.blend,.75*pred.unet+.25*pred.ensemble,atol=1e-12,rtol=0)
 lookup={}
 for i,r in labels.iterrows():
  for j,h in enumerate([30,60,120,180]):lookup[r.airport_id,r.time,h]=(int(truth[i,j]),float(ep[i,j]),int(r.split))
 for r in pred.itertuples():
  y,e,s=lookup[r.airport_id,r.time,r.minutes];assert r.actual==y and r.split==s and abs(r.ensemble-e)<1e-12
 checks=0
 for row in perf.itertuples():
  d=pred[(pred.split=={'train':0,'validation':1,'test':2}[row.split])&(pred.minutes==row.minutes)];prob=d.ensemble.to_numpy() if row.model=='앙상블 단독' else d.blend.to_numpy();y=d.actual.to_numpy().astype(bool);active=prob>=row.threshold;tp=int((active&y).sum());fp=int((active&~y).sum());fn=int((~active&y).sum());tn=int((~active&~y).sum())
  assert (tp,fp,fn,tn)==(row.TP,row.FP,row.FN,row.TN);assert len(d)==row.N
  checks+=1
 for part in [0,1,2]:
  for other in [0,1,2]:
   if part!=other:assert not set(labels[labels.split==part].date)&set(labels[labels.split==other].date)
 out=dict(all_passed=True,confusion_matrices_verified=checks,exact_unet75_ensemble25_formula_verified=True,same_ground_truth_and_samples=True,ensemble_values_match_supplied_input=True,date_splits_disjoint=True,actual_gpu=cfg['runtime'],fixed_probability_thresholds=[.7,.8],counts=labels.groupby('split').size().to_dict())
 (a.results/'independent_verification.json').write_text(json.dumps(out,indent=2),encoding='utf-8');print('VERIFICATION_RESULT='+json.dumps(out),flush=True)

if __name__=='__main__':main()
