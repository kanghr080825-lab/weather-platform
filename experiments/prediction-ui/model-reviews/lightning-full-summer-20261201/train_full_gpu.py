"""Full-summer lightning-history spatial U-Net. CUDA only, test after selection."""
from pathlib import Path
import argparse,json,csv,copy,time,hashlib,random,platform
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import Dataset,DataLoader
from sklearn.linear_model import LogisticRegression

H=[30,60,120,180];STEPS=[3,6,12,18]

def block(a,b):
 return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.GroupNorm(4,b),nn.SiLU(),nn.Conv2d(b,b,3,padding=1),nn.GroupNorm(4,b),nn.SiLU())

class LightningUNet(nn.Module):
 def __init__(self):
  super().__init__();self.e1=block(6,8);self.e2=block(8,16);self.b=block(16,32);self.d2=block(48,16);self.d1=block(24,8);self.out=nn.Conv2d(8,4,1)
 def forward(self,x):
  a=self.e1(x);b=self.e2(F.max_pool2d(a,2));c=self.b(F.max_pool2d(b,2));d=self.d2(torch.cat([F.interpolate(c,size=b.shape[-2:],mode='bilinear',align_corners=False),b],1));return self.out(self.d1(torch.cat([F.interpolate(d,size=a.shape[-2:],mode='bilinear',align_corners=False),a],1)))

def weighted_loss(logits,y,base,multiplier):
 # Positive term -log(p) grows as an actual lightning occurrence is missed.
 # Weight applies to all positive labels; it is not a hard thresholded FN count.
 weight=base[None,:,None,None]*multiplier
 return F.binary_cross_entropy_with_logits(logits,y,pos_weight=weight)

def metrics(y,p,th):
 y=np.asarray(y).astype(bool).ravel();pred=np.asarray(p).ravel()>=th
 tp=int((y&pred).sum());fp=int((~y&pred).sum());fn=int((y&~pred).sum());tn=int((~y&~pred).sum())
 return dict(N=len(y),positive=int(y.sum()),TP=tp,FP=fp,FN=fn,TN=tn,POD=tp/(tp+fn) if tp+fn else None,FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn) if tp+fp+fn else None)

def curve(y,p):
 y=np.asarray(y).astype(int).ravel();p=np.asarray(p).ravel();assert y.sum()>0
 order=np.argsort(-p,kind='stable');p=p[order];y=y[order];end=np.r_[p[:-1]!=p[1:],True];tp=np.cumsum(y)[end];fp=np.cumsum(1-y)[end];pos=int(y.sum())
 return [dict(threshold=float(t),TP=int(a),FP=int(b),POD=float(a/pos),FAR=float(b/(a+b)),CSI=float(a/(pos+b))) for t,a,b in zip(p[end],tp,fp)]

def choose(c,target=None,above=-1):
 q=[r for r in c if r['threshold']>above and (target is None or r['POD']+1e-12>=target)]
 if not q:return None
 return min(q,key=(lambda r:(-r['CSI'],-r['POD'],r['FAR'],-r['threshold'])) if target is None else (lambda r:(r['FAR'],-r['CSI'],-r['POD'],-r['threshold'])))

class SummerData:
 def __init__(self,p,manifest):
  self.grids={};self.targets={};self.airtruth={};self.origins={};self.parts={k:[] for k in ['train','earlystop','calibration','selection','test']};self.dates={}
  for rec in manifest['records']:
   yr=rec['year'];f=p/f'summer_{yr}.npz';assert hashlib.sha256(f.read_bytes()).hexdigest()==rec['prepared_sha256']
   a=np.load(f);g=a['grid'];known=a['known'];ac=a['airport_counts'];self.grids[yr]=g
   origins=np.arange(6,len(g)-18+1,6);origins=np.array([i for i in origins if known[i-6:i+18].all()])
   assert len(origins)>0
   prefix=np.concatenate([np.zeros((1,*g.shape[1:]),dtype=np.int32),np.cumsum(g>0,axis=0,dtype=np.int32)])
   targets=np.stack([(prefix[origins+s]-prefix[origins])>0 for s in STEPS],1);del prefix
   ap=np.concatenate([np.zeros((1,21),dtype=np.uint64),np.cumsum(ac,axis=0,dtype=np.uint64)])
   self.targets[yr]=targets;self.airtruth[yr]=np.stack([(ap[origins+s]-ap[origins])>0 for s in STEPS],1);self.origins[yr]=origins
   ts=pd.Timestamp(year=yr,month=6,day=1)+pd.to_timedelta(origins*10,unit='m');self.dates[yr]=ts
   for j,t in enumerate(ts):
    part='train' if yr<=2023 else 'test' if yr==2025 else {6:'earlystop',7:'calibration',8:'selection'}[t.month]
    self.parts[part].append((yr,j))
   print('LOADED_YEAR',yr,'valid_origins',len(origins),flush=True)

class Samples(Dataset):
 def __init__(self,data,part):self.data=data;self.rows=data.parts[part]
 def __len__(self):return len(self.rows)
 def __getitem__(self,k):
  yr,j=self.rows[k];i=self.data.origins[yr][j]
  x=(np.log1p(self.data.grids[yr][i-6:i].astype(np.float32))/np.float32(np.log(256.))).astype(np.float32)
  return torch.from_numpy(x),torch.from_numpy(self.data.targets[yr][j].astype(np.float32)),k

def loader(data,part,shuffle=False):
 return DataLoader(Samples(data,part),batch_size=32,shuffle=shuffle,num_workers=0,pin_memory=True,generator=torch.Generator().manual_seed(23))

def airport_masks(manifest):
 west,east,south,north=manifest['bounds_lonlat'];s=manifest['grid_size'];lon=west+(np.arange(s)+.5)*(east-west)/s;lat=south+(np.arange(s)+.5)*(north-south)/s;lon,lat=np.meshgrid(lon,lat);a=np.radians(lat);b=np.radians(lon);m=[]
 for airport in manifest['airports']:
  c,d=np.radians([airport['latitude'],airport['longitude']]);km=6371.0088*2*np.arcsin(np.sqrt(np.clip(np.sin((a-c)/2)**2+np.cos(a)*np.cos(c)*np.sin((b-d)/2)**2,0,1)));q=km<=50;assert q.any();m.append(torch.tensor(q.flatten(),device='cuda'))
 return m

@torch.inference_mode()
def predict(model,data,part,masks):
 model.eval();out=[]
 for x,y,k in loader(data,part):
  z=model(x.cuda(non_blocking=True)).flatten(2)
  out.append(torch.stack([z[:,:,m].amax(2) for m in masks],2).cpu().numpy())
 rows=data.parts[part];truth=np.stack([data.airtruth[yr][j] for yr,j in rows]);return np.concatenate(out),truth

def calibrate(raw,truth):
 cals=[]
 for j in range(4):
  x=raw[:,j].ravel();y=truth[:,j].ravel();assert len(np.unique(y))==2
  model=LogisticRegression(C=1,max_iter=1000).fit(x[:,None],y)
  if model.coef_[0,0]<=0:raise RuntimeError('Nonpositive calibration slope: model has not learned useful ranking')
  cals.append(dict(coef=float(model.coef_[0,0]),intercept=float(model.intercept_[0])))
 return cals

def probabilities(raw,cals):
 out=np.empty(raw.shape,dtype=np.float64)
 for j,c in enumerate(cals):out[:,j]=1/(1+np.exp(-np.clip(raw[:,j]*c['coef']+c['intercept'],-50,50)))
 return np.maximum.accumulate(out,axis=1)

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--base-epochs',type=int,default=8);ap.add_argument('--fine-epochs',type=int,default=4);args=ap.parse_args()
 if not torch.cuda.is_available():raise RuntimeError('CUDA GPU required; no CPU training fallback')
 out=args.output;out.mkdir(parents=True,exist_ok=True);started=time.time()
 manifest=json.loads((args.data/'manifest.json').read_text(encoding='utf-8'));data=SummerData(args.data,manifest);masks=airport_masks(manifest)
 splits={k:len(v) for k,v in data.parts.items()};assert all(splits.values());assert max(yr for yr,j in data.parts['train'])<2024
 pos=np.zeros(4);count=0
 for yr in range(2016,2024):pos+=data.targets[yr].sum(axis=(0,2,3));count+=len(data.targets[yr])*manifest['grid_size']**2
 base=torch.tensor(np.clip((count-pos)/np.maximum(pos,1),1,30),dtype=torch.float32,device='cuda')
 print('GPU',torch.cuda.get_device_name(0),'SPLITS',splits,'BASE_POS_WEIGHT',base.tolist(),flush=True)
 random.seed(23);np.random.seed(23);torch.manual_seed(23);torch.cuda.manual_seed_all(23);torch.backends.cudnn.deterministic=True;torch.backends.cudnn.benchmark=False
 initial=LightningUNet().state_dict();history=[];candidates=[]
 def fit(name,state,multiplier,epochs):
  torch.manual_seed(23);model=LightningUNet().cuda();model.load_state_dict(state);opt=torch.optim.AdamW(model.parameters(),lr=1e-3 if name=='baseline' else 1e-4,weight_decay=1e-3);best=float('inf');beststate=None;stale=0
  for epoch in range(1,epochs+1):
   model.train();total=n=0;tick=time.time()
   for x,y,k in loader(data,'train',True):
    x=x.cuda(non_blocking=True);y=y.cuda(non_blocking=True);opt.zero_grad(set_to_none=True);loss=weighted_loss(model(x),y,base,multiplier);assert torch.isfinite(loss);loss.backward();nn.utils.clip_grad_norm_(model.parameters(),5);opt.step();total+=loss.item()*len(x);n+=len(x)
   model.eval();val=vn=0
   with torch.no_grad():
    for x,y,k in loader(data,'earlystop'):
     loss=weighted_loss(model(x.cuda()),y.cuda(),base,multiplier);val+=loss.item()*len(x);vn+=len(x)
   val/=vn;record=dict(candidate=name,epoch=epoch,multiplier=multiplier,train_loss=total/n,earlystop_loss=val,seconds=time.time()-tick);history.append(record);(out/'training_history.json').write_text(json.dumps(history,indent=2));print('EPOCH',json.dumps(record),flush=True)
   if val<best-1e-6:best=val;beststate={k:v.detach().cpu().clone() for k,v in model.state_dict().items()};stale=0
   else:stale+=1
   if stale>=2:break
  assert beststate is not None;model.load_state_dict(beststate)
  cr,cy=predict(model,data,'calibration',masks);cals=calibrate(cr,cy);sr,sy=predict(model,data,'selection',masks);sp=probabilities(sr,cals);settings={};rank=[]
  for j,h in enumerate(H):
   cc=curve(sy[:,j],sp[:,j]);caution=choose(cc,.98);danger=choose(cc,.95,above=caution['threshold']);csi=choose(cc)
   # Ordered thresholds may be infeasible for tied scores; record and exclude that candidate.
   settings[str(h)]=dict(caution=caution,danger=danger,csi=csi);rank.append(danger)
  feasible=all(r is not None for r in rank)
  score=float(np.mean([r['FAR'] for r in rank])) if feasible else float('inf')
  info=dict(name=name,multiplier=multiplier,mean_selection_danger_FAR=score if feasible else None,feasible=feasible,calibrators=cals,horizons=settings)
  path=out/f'{name}.pt';torch.save(dict(state_dict=beststate,architecture='LightningUNet',manifest=manifest,info=info),path);info['checkpoint_sha256']=hashlib.sha256(path.read_bytes()).hexdigest();candidates.append(info);(out/'validation_candidates.json').write_text(json.dumps(candidates,ensure_ascii=False,indent=2),encoding='utf-8');print('CANDIDATE_DONE',name,'validation_FAR',score,flush=True)
  return beststate
 baseline=fit('baseline',initial,1.,args.base_epochs)
 for multiplier in [1.,1.5,2.]:fit('finetune_x'+str(multiplier).replace('.','p'),baseline,multiplier,args.fine_epochs)
 valid=[c for c in candidates if c['feasible']];assert valid
 winner=min(valid,key=lambda c:(c['mean_selection_danger_FAR'],-np.mean([c['horizons'][str(h)]['danger']['CSI'] for h in H]),c['multiplier']))
 # Lock winner and thresholds BEFORE any 2025 forward pass or test metric.
 locked=dict(selected=winner,selection_rule='Minimum mean 2024-Aug FAR at POD>=.95, danger threshold strictly above caution POD>=.98; tie higher mean CSI then lower penalty',manifest=manifest,splits=splits,base_pos_weight=base.tolist(),runtime=dict(device='cuda',gpu=torch.cuda.get_device_name(0),torch=str(torch.__version__),cuda=torch.version.cuda,python=platform.python_version()),status='research_candidate_not_deployed',architecture='lightning-history-only spatial U-Net; no legacy blend')
 (out/'selected_config.json').write_text(json.dumps(locked,ensure_ascii=False,indent=2),encoding='utf-8');print('SELECTION_LOCKED',winner['name'],flush=True)
 report=[]
 for c in candidates:
  if c['name'] not in {winner['name'],'baseline','finetune_x1p0'}:continue
  ck=torch.load(out/f"{c['name']}.pt",map_location='cpu',weights_only=False);model=LightningUNet().cuda();model.load_state_dict(ck['state_dict']);raw,y=predict(model,data,'test',masks);p=probabilities(raw,c['calibrators'])
  records=[]
  for j,h in enumerate(H):
   for stage in ['caution','danger','csi']:
    sel=c['horizons'][str(h)][stage]
    if sel is None:continue
    report.append(dict(candidate=c['name'],selected=c['name']==winner['name'],minutes=h,stage=stage,threshold=sel['threshold'],**metrics(y[:,j],p[:,j],sel['threshold'])))
   for i,(yr,k) in enumerate(data.parts['test']):
    for ai,airport in enumerate(manifest['airports']):records.append(dict(time=str(data.dates[yr][k]),airport_id=airport['id'],minutes=h,actual=int(y[i,j,ai]),probability=float(p[i,j,ai])))
  pd.DataFrame(records).to_csv(out/f"test_predictions_{c['name']}.csv.gz",index=False)
 pd.DataFrame(report).to_csv(out/'performance.csv',index=False,encoding='utf-8-sig');locked['total_seconds']=time.time()-started;(out/'run_complete.json').write_text(json.dumps(locked,ensure_ascii=False,indent=2),encoding='utf-8');print('TRAINING_COMPLETE',json.dumps(dict(selected=winner['name'],seconds=time.time()-started,performance=report)),flush=True)

if __name__=='__main__':main()
