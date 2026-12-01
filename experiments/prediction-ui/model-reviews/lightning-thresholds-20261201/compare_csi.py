"""Select validation CSI maxima from the verified GPU threshold curve."""
from pathlib import Path
import csv,gzip,json,hashlib

def measure(rows,threshold):
 c=dict(TP=0,FP=0,FN=0,TN=0)
 for r in rows:
  actual=int(float(r['actual']));pred=.75*float(r['unet'])+.25*float(r['ensemble'])>=threshold
  c['TP' if pred and actual else 'FP' if pred else 'FN' if actual else 'TN']+=1
 tp,fp,fn=c['TP'],c['FP'],c['FN']
 return dict(N=len(rows),**c,POD=tp/(tp+fn),FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn))

def main():
 p=Path(__file__).resolve().parent;out=p/'results'
 cfg=json.loads((out/'thresholds.json').read_text(encoding='utf-8'))
 proof=json.loads((out/'verification.json').read_text())
 curve_path=out/'validation_curve.csv'
 assert hashlib.sha256(curve_path.read_bytes()).hexdigest()==proof['sha256']['validation_curve.csv']
 with curve_path.open(encoding='utf-8-sig') as f:curve=list(csv.DictReader(f))
 data=p/'data/paired_probabilities.csv.gz'
 assert hashlib.sha256(data.read_bytes()).hexdigest()==cfg['identity']['input_sha256']
 with gzip.open(data,'rt',encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
 selected={};comparison=[]
 for h in [30,60,120,180]:
  candidates=[r for r in curve if int(r['minutes'])==h]
  best=min(candidates,key=lambda r:(-float(r['CSI']),-float(r['POD']),float(r['FAR']),int(r['FP']),-float(r['threshold'])))
  th=float(best['threshold'])
  val=[r for r in rows if int(r['minutes'])==h and r['split']=='validation']
  test=[r for r in rows if int(r['minutes'])==h and r['split']=='test']
  v=measure(val,th)
  for k in ['TP','FP']:assert v[k]==int(best[k])
  assert abs(v['CSI']-float(best['CSI']))<1e-14
  selected[str(h)]=dict(threshold=th,validation=v)
  for label,t in [('주의 이상',cfg['horizons'][str(h)]['caution']),('위험',cfg['horizons'][str(h)]['danger']),('CSI 최대',th)]:
   comparison.append(dict(minutes=h,criterion=label,threshold=t,**measure(test,t)))
 result=dict(version='lightning-unet75-csi-20261201-v1',blend=cfg['blend'],horizons=selected,policy='Maximize validation CSI without POD floor; ties: higher POD, lower FAR, fewer FP, higher threshold',validation_dates=cfg['validation_dates'],test_dates=cfg['test_dates'],identity=cfg['identity'],source_gpu_runtime=cfg['runtime'],curve_sha256=proof['sha256']['validation_curve.csv'],status='retrospective_candidate_not_airport_validated')
 (out/'csi_thresholds.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 with (out/'criteria_comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(comparison[0]));w.writeheader();w.writerows(comparison)
 print(json.dumps(comparison,ensure_ascii=False))

if __name__=='__main__':main()
