"""Apply published thresholds without Colab, GPU, NumPy, or re-tuning."""
import json,math
from pathlib import Path

class LightningAlerts:
 def __init__(self,path):
  self.config=json.loads(Path(path).read_text(encoding='utf-8'))
  if self.config['blend']!={'unet':.75,'ensemble':.25}:raise ValueError('Blend version mismatch')
  for spec in self.config['horizons'].values():
   if not 0<=spec['caution']<spec['danger']<=1:raise ValueError('Invalid ordered thresholds')

 def predict(self,minutes,unet_probability,ensemble_probability,*,checkpoint_sha256):
  spec=self.config['horizons'][str(minutes)]
  expected=self.config['identity']['unet_checkpoints']['heads5' if int(minutes)==180 else 'heads4']
  if checkpoint_sha256!=expected:raise ValueError('U-Net weights differ from tuned checkpoint')
  values=[float(unet_probability),float(ensemble_probability)]
  if not all(math.isfinite(p) and 0<=p<=1 for p in values):raise ValueError('Missing/invalid probability; do not label safe')
  p=.75*values[0]+.25*values[1]
  stage='위험' if p>=spec['danger'] else '주의' if p>=spec['caution'] else '경보 기준 미만'
  return dict(minutes=int(minutes),probability=p,stage=stage,version=self.config['version'])
