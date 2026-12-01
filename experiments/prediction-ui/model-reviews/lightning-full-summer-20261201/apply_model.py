"""CPU inference of the selected full-summer lightning model, without Colab."""
from pathlib import Path
import hashlib,json
import numpy as np
import pandas as pd
import torch
from train_full_gpu import LightningUNet,probabilities,H

class LightningForecast:
 def __init__(self,config_path,checkpoint_path):
  self.config=json.loads(Path(config_path).read_text(encoding='utf-8'));self.selected=self.config['selected'];p=Path(checkpoint_path)
  if hashlib.sha256(p.read_bytes()).hexdigest()!=self.selected['checkpoint_sha256']:raise ValueError('Checkpoint differs from selected model')
  ck=torch.load(p,map_location='cpu',weights_only=True);self.model=LightningUNet();self.model.load_state_dict(ck['state_dict']);self.model.eval();self.manifest=self.config['manifest']
  west,east,south,north=self.manifest['bounds_lonlat'];s=self.manifest['grid_size'];lon=west+(np.arange(s)+.5)*(east-west)/s;lat=south+(np.arange(s)+.5)*(north-south)/s;lon,lat=np.meshgrid(lon,lat);a=np.radians(lat);b=np.radians(lon);self.masks=[]
  for airport in self.manifest['airports']:
   c,d=np.radians([airport['latitude'],airport['longitude']]);km=6371.0088*2*np.arcsin(np.sqrt(np.clip(np.sin((a-c)/2)**2+np.cos(a)*np.cos(c)*np.sin((b-d)/2)**2,0,1)));self.masks.append(km<=50)

 @torch.inference_mode()
 def predict(self,history_counts,bin_end_times,origin,*,all_bins_observed):
  a=np.asarray(history_counts);s=self.manifest['grid_size'];ts=pd.DatetimeIndex(pd.to_datetime(bin_end_times));t=pd.Timestamp(origin)
  if a.shape!=(6,s,s) or not np.isfinite(a).all() or (a<0).any():raise ValueError('Need six finite nonnegative lightning-count grids')
  if not all_bins_observed or len(ts)!=6 or ts[-1]!=t or not ((ts[1:]-ts[:-1])==pd.Timedelta(minutes=10)).all():raise ValueError('Missing or noncontiguous history; do not report no lightning')
  x=(np.log1p(np.minimum(a,255).astype(np.float32))/np.float32(np.log(256.))).astype(np.float32);z=self.model(torch.from_numpy(x[None])).numpy()[0];raw=np.stack([z[:,m].max(axis=1) for m in self.masks],1)[None];p=probabilities(raw,self.selected['calibrators'])[0];rows=[]
  for j,h in enumerate(H):
   spec=self.selected['horizons'][str(h)];caution=spec['caution']['threshold'];danger=spec['danger']['threshold']
   for i,airport in enumerate(self.manifest['airports']):
    probability=float(p[j,i]);stage='위험' if probability>=danger else '주의' if probability>=caution else '경보 기준 미만'
    rows.append(dict(airport_id=airport['id'],minutes=h,probability=probability,stage=stage))
  return rows

