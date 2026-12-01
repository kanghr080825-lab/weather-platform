from pathlib import Path
import argparse,json,time,random,hashlib
import numpy as np,pandas as pd,torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import Dataset,DataLoader
from sklearn.linear_model import LogisticRegression

def block(a,b):return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.GroupNorm(4,b),nn.SiLU(),nn.Conv2d(b,b,3,padding=1),nn.GroupNorm(4,b),nn.SiLU())
class Encoder(nn.Module):
 def __init__(self):
  super().__init__();self.e1=block(12,8);self.e2=block(8,16);self.b=block(16,32);self.d2=block(48,16);self.d1=block(24,8)
 def forward(self,x):
  a=self.e1(x.flatten(1,2));b=self.e2(F.max_pool2d(a,2));c=self.b(F.max_pool2d(b,2));d=self.d2(torch.cat([F.interpolate(c,size=b.shape[-2:],mode='bilinear',align_corners=False),b],1));e=self.d1(torch.cat([F.interpolate(d,size=a.shape[-2:],mode='bilinear',align_corners=False),a],1));return torch.cat([e.mean((2,3)),e.amax((2,3)),e[:,:,31:33,31:33].mean((2,3))],1)
class Fusion(nn.Module):
 def __init__(self,n):
  super().__init__();self.radar=Encoder();self.tab=nn.Sequential(nn.Linear(n,64),nn.SiLU(),nn.Dropout(.15),nn.Linear(64,32),nn.SiLU());self.head=nn.Sequential(nn.Linear(56,48),nn.SiLU(),nn.Dropout(.15),nn.Linear(48,4))
 def forward(self,x,t):return self.head(torch.cat([self.radar(x),self.tab(t)],1))

def measure(y,p,th):
 y=np.asarray(y).astype(bool);a=p>=th;tp=int((a&y).sum());fp=int((a&~y).sum());fn=int((~a&y).sum());tn=int((~a&~y).sum())
 return dict(N=len(y),positive=int(y.sum()),TP=tp,FP=fp,FN=fn,TN=tn,POD=tp/(tp+fn) if tp+fn else None,FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn) if tp+fp+fn else None)

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
 if not torch.cuda.is_available():raise RuntimeError('CUDA GPU required; no CPU training fallback')
 start=time.time();a.output.mkdir(parents=True,exist_ok=True);meta=json.loads((a.data/'metadata.json').read_text(encoding='utf-8'));labels=pd.read_csv(a.data/'labels.csv',dtype={'airport_id':str});x=np.load(a.data/'features.npy');y=np.load(a.data/'targets.npy')[:,:,2].astype('float32');seq=np.load(a.data/'sequence.npy');radar=np.load(a.data/'radar.npy',mmap_mode='r');ep=np.load(a.data/'ensemble_probability.npy');split=labels.split.to_numpy();tr=split==0;va=split==1
 assert ep.shape==y.shape and len(x)==len(labels)==len(seq)
 median=np.nan_to_num(np.nanmedian(x[tr],axis=0));clean=np.where(np.isfinite(x),x,median);mean=clean[tr].mean(0);sd=np.maximum(clean[tr].std(0),1e-4);tab=np.concatenate([np.clip((clean-mean)/sd,-10,10),(~np.isfinite(x)).astype('float32')],1).astype('float32');np.savez(a.output/'tab_scaler.npz',median=median,mean=mean,sd=sd)
 ids={part:np.flatnonzero(split==part) for part in [0,1,2]}
 class Samples(Dataset):
  def __init__(self,part):self.ids=ids[part]
  def __len__(self):return len(self.ids)
  def __getitem__(self,k):
   i=self.ids[k];v=np.array(radar[seq[i],int(labels.station_index.iloc[i])],copy=True).astype('float32')/np.float32(255)
   return torch.from_numpy(v),torch.from_numpy(tab[i]),torch.from_numpy(y[i]),i
 def loader(part,shuffle=False):return DataLoader(Samples(part),batch_size=64,shuffle=shuffle,num_workers=0,pin_memory=True,generator=torch.Generator().manual_seed(23))
 random.seed(23);np.random.seed(23);torch.manual_seed(23);torch.cuda.manual_seed_all(23);torch.backends.cudnn.deterministic=True;torch.backends.cudnn.benchmark=False
 model=Fusion(tab.shape[1]).cuda();positive=y[tr].mean(0);weight=torch.tensor(np.minimum(10,(1-positive)/np.maximum(positive,1e-9))*2,dtype=torch.float32,device='cuda');opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.001);best=float('inf');state=None;stale=0;history=[]
 for epoch in range(1,21):
  model.train();loss_total=n=0;tick=time.time()
  for xx,tt,yy,i in loader(0,True):
   opt.zero_grad(set_to_none=True);loss=F.binary_cross_entropy_with_logits(model(xx.cuda(),tt.cuda()),yy.cuda(),pos_weight=weight);assert torch.isfinite(loss);loss.backward();nn.utils.clip_grad_norm_(model.parameters(),5);opt.step();loss_total+=loss.item()*len(xx);n+=len(xx)
  model.eval();v=vn=0
  with torch.no_grad():
   for xx,tt,yy,i in loader(1):v+=F.binary_cross_entropy_with_logits(model(xx.cuda(),tt.cuda()),yy.cuda(),pos_weight=weight).item()*len(xx);vn+=len(xx)
  v/=vn;record=dict(epoch=epoch,train_loss=loss_total/n,validation_loss=v,seconds=time.time()-tick);history.append(record);print('EPOCH',json.dumps(record),flush=True)
  if v<best-1e-5:best=v;state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()};stale=0
  else:stale+=1
  if stale>=4:break
 assert state is not None;model.load_state_dict(state);model.eval();raw=np.empty_like(y)
 with torch.inference_mode():
  for part in [0,1,2]:
   for xx,tt,yy,idx in loader(part):raw[idx.numpy()]=model(xx.cuda(),tt.cuda()).cpu().numpy()
 up=np.empty(y.shape,dtype='float64');cals=[]
 for j,h in enumerate(meta['horizons']):
  if len(np.unique(y[va,j]))<2:raise ValueError('Validation needs both classes to calibrate')
  cal=LogisticRegression(C=1,max_iter=500).fit(raw[va,j,None],y[va,j]);up[:,j]=cal.predict_proba(raw[:,j,None])[:,1];cals.append(dict(coef=float(cal.coef_[0,0]),intercept=float(cal.intercept_[0])))
 up=np.maximum.accumulate(up,axis=1);blend=.75*up+.25*ep;assert np.allclose(blend,.75*up+.25*ep,rtol=0,atol=0)
 cfg=dict(architecture='radar U-Net encoder + same radar/lightning tabular inputs; four lightning heads',blend=dict(unet=.75,ensemble=.25),thresholds=dict(caution=.7,danger=.8),calibrators=cals,metadata=meta,seed=23,additional_positive_penalty=2,runtime=dict(device='cuda',gpu=torch.cuda.get_device_name(0),torch=str(torch.__version__),cuda=torch.version.cuda,seconds=time.time()-start),training_from_scratch=True,scope='Research comparison, not deployed')
 torch.save(dict(state_dict=state,config=cfg),a.output/'unet.pt');cfg['checkpoint_sha256']=hashlib.sha256((a.output/'unet.pt').read_bytes()).hexdigest();(a.output/'config.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8');(a.output/'training_history.json').write_text(json.dumps(history,indent=2),encoding='utf-8')
 records=[];predictions=[]
 for part,label in [(0,'train'),(1,'validation'),(2,'test')]:
  mask=split==part
  for j,h in enumerate(meta['horizons']):
   for name,p in [('앙상블 단독',ep),('U-Net75+앙상블25',blend)]:
    for stage,th in [('주의 이상',.7),('위험',.8)]:records.append(dict(split=label,model=name,minutes=h,stage=stage,threshold=th,**measure(y[mask,j],p[mask,j],th)))
 for i,r in labels.iterrows():
  for j,h in enumerate(meta['horizons']):predictions.append(dict(airport_id=r.airport_id,time=r.time,split=int(r.split),minutes=h,actual=int(y[i,j]),unet=float(up[i,j]),ensemble=float(ep[i,j]),blend=float(blend[i,j])))
 pd.DataFrame(records).to_csv(a.output/'performance.csv',index=False,encoding='utf-8-sig');pd.DataFrame(predictions).to_csv(a.output/'paired_predictions.csv.gz',index=False);print('COMMON_COMPARISON_RESULT='+json.dumps([r for r in records if r['split']=='test'],ensure_ascii=False),flush=True);print('COMPARISON_COMPLETE',cfg['runtime'],flush=True)

if __name__=='__main__':main()
