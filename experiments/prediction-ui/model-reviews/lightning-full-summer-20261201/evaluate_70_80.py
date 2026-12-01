"""Evaluate fixed probability thresholds .70/.80; never optimize on test."""
from pathlib import Path
import argparse,json,hashlib
import pandas as pd
import torch
from train_full_gpu import SummerData,LightningUNet,airport_masks,predict,probabilities,metrics,H

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--results',type=Path,required=True);ap.add_argument('--inputs',type=Path);a=ap.parse_args();p=a.results
 cfg=json.loads((p/'selected_config.json').read_text(encoding='utf-8'));selected=cfg['selected'];name=selected['name'];records=[]
 def add(split,raw,y):
  for j,h in enumerate(H):
   for stage,th in [('주의 이상',.70),('위험',.80)]:records.append(dict(split=split,candidate=name,minutes=h,stage=stage,threshold=th,**metrics(y[:,j],raw[:,j],th)))
 # Saved test probabilities suffice for a new threshold evaluation without GPU.
 df=pd.read_csv(p/f'test_predictions_{name}.csv.gz')
 for h in H:
  q=df[df.minutes==h]
  for stage,th in [('주의 이상',.70),('위험',.80)]:records.append(dict(split='test_2025',candidate=name,minutes=h,stage=stage,threshold=th,**metrics(q.actual,q.probability,th)))
 if a.inputs:
  if not torch.cuda.is_available():raise RuntimeError('GPU required for train/validation neural inference; test replay alone needs no GPU')
  manifest=json.loads((a.inputs/'manifest.json').read_text(encoding='utf-8'));data=SummerData(a.inputs,manifest);masks=airport_masks(manifest);ck=p/f'{name}.pt'
  assert hashlib.sha256(ck.read_bytes()).hexdigest()==selected['checkpoint_sha256']
  state=torch.load(ck,map_location='cpu',weights_only=True);model=LightningUNet().cuda();model.load_state_dict(state['state_dict'])
  for part in ['train','earlystop','calibration','selection']:
   raw,y=predict(model,data,part,masks);add(part,probabilities(raw,selected['calibrators']),y)
 out=p/'fixed_probability_70_80.csv';pd.DataFrame(records).to_csv(out,index=False,encoding='utf-8-sig')
 (p/'fixed_probability_70_80_policy.json').write_text(json.dumps(dict(caution_probability=.70,danger_probability=.80,interpretation='Probability cutoffs, not target recall',model=name,retrained_for_threshold_change=False,train_and_validation_are_not_holdout_performance=True),indent=2),encoding='utf-8')
 print('FIXED_70_80_RESULT='+json.dumps(records,ensure_ascii=False))

if __name__=='__main__':main()
