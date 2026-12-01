"""Existing weather only. Same evaluation cohorts; retraining candidate; old benchmark values are never overwritten."""
from pathlib import Path
import ast,json,time,random,hashlib,zipfile,platform
import numpy as np,pandas as pd,torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import Dataset,DataLoader
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_curve,average_precision_score,brier_score_loss,roc_auc_score
import argparse,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
parser=argparse.ArgumentParser()
parser.add_argument('--data',type=Path,required=True)
parser.add_argument('--truth',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
DATA=args.data;OUT=args.output;OUT.mkdir(parents=True,exist_ok=True);ROOT=OUT.parent
GPU=False;device=torch.device('cpu');torch.set_num_threads(2);SEED=23
HORIZONS=[30, 60, 120, 180, 240];NH=len(HORIZONS)
labels=pd.read_csv(DATA/'labels.csv');truth=pd.read_csv(args.truth);assert np.array_equal(labels[['STN','time']].to_numpy(),truth[['STN','time']].to_numpy());assert np.array_equal(labels.split,truth.split);seq=np.load(DATA/'sequence.npy');tab=np.load(DATA/'tab.npy');bank=np.load(DATA/'radar.npy',mmap_mode='r');metadata=json.loads((DATA/'metadata.json').read_text(encoding='utf-8'));raincols=['mm_30m','mm_1h','mm_2h','mm_3h','mm_4h'];yall=truth[raincols+[f'lgt_{h}' for h in HORIZONS]].fillna(-1).to_numpy(dtype='float32');indices={i:np.flatnonzero(truth.split.to_numpy()==i) for i in range(3)}
from selected_rain_unet import UNetEncoder
class Weather(Dataset):
 def __init__(self,part):self.ids=indices[part]
 def __len__(self):return len(self.ids)
 def __getitem__(self,j):
  i=self.ids[j];x=np.array(bank[seq[i],int(labels.station_index.iloc[i])],copy=True).astype('float32')/255;return torch.from_numpy(x),torch.from_numpy(tab[i]),torch.from_numpy(yall[i]),int(i)
class Fusion(nn.Module):
 def __init__(self,kind):
  super().__init__();self.radar=UNetEncoder() if kind=='U-Net' else ConvLSTMEncoder();n=24 if kind=='U-Net' else 36;self.tab=nn.Sequential(nn.Linear(tab.shape[1],64),nn.SiLU(),nn.Dropout(.15),nn.Linear(64,32),nn.SiLU());self.head=nn.Sequential(nn.Linear(n+32,48),nn.SiLU(),nn.Dropout(.15),nn.Linear(48,3*NH))
 def forward(self,x,t):return self.head(torch.cat([self.radar(x),self.tab(t)],1)).reshape(-1,NH,3)
weights=[]
for j in range(NH):
 train=yall[indices[0]];rain=train[:,j];lgt=train[:,j+NH];rp=float((rain[rain>=0]>=.1).mean());lp=float(lgt[lgt>=0].mean());weights.append((torch.tensor(min(10,(1-lp)/lp),device=device),torch.tensor(min(10,(1-rp)/rp),device=device)))
def objective(pred,y):
 total=pred.sum()*0
 for j,(lw,rw) in enumerate(weights):
  ml=y[:,j+NH]>=0;mr=y[:,j]>=0;mp=y[:,j]>=.1
  if ml.any():total=total+F.binary_cross_entropy_with_logits(pred[ml,j,0],y[ml,j+NH],pos_weight=lw)
  if mr.any():total=total+F.binary_cross_entropy_with_logits(pred[mr,j,1],(y[mr,j]>=.1).float(),pos_weight=rw)
  if mp.any():total=total+F.smooth_l1_loss(F.softplus(pred[mp,j,2]),torch.log1p(y[mp,j]))
 return total/NH
def loader(part,shuffle=False):return DataLoader(Weather(part),batch_size=64,shuffle=shuffle,num_workers=0,pin_memory=GPU,generator=torch.Generator().manual_seed(SEED))
def infer(model,part):
 model.eval();parts=[];ids=[];start=time.perf_counter()
 with torch.no_grad():
  for x,t,y,i in loader(part):parts.append(model(x.to(device),t.to(device)).cpu().numpy());ids.extend(i.numpy())
 if GPU:torch.cuda.synchronize()
 assert np.array_equal(ids,indices[part]);return np.concatenate(parts),time.perf_counter()-start
def calibrate(v,t,y):
 cal=LogisticRegression(C=1,max_iter=500).fit(v.reshape(-1,1),y.astype(int));return cal.predict_proba(v.reshape(-1,1))[:,1],cal.predict_proba(t.reshape(-1,1))[:,1],dict(coef=float(cal.coef_[0,0]),intercept=float(cal.intercept_[0]))
def threshold(y,p):
 a,b,t=precision_recall_curve(y,p);f=2*a[:-1]*b[:-1]/np.maximum(a[:-1]+b[:-1],1e-12);return float(t[np.argmax(f)])
def truth_hash(frame,y):
 d=frame[['STN','time']].copy();d['actual']=y;d=d.sort_values(['STN','time']);s=''.join(f'{int(r.STN)},{r.time},{float(r.actual):.6f}\n' for r in d.itertuples());return hashlib.sha256(s.encode()).hexdigest()
def measure(model,variant,kind,target,frame,y,p,th=None,fit=None,ms=None):
 y=np.asarray(y);p=np.asarray(p);r=dict(model=model+('+검증보정' if variant=='corrected' else '+관측결합'),architecture=model,variant=variant,kind=kind,target=target,N=len(y),positive=int((y>=.1).sum()),truth_sha256=truth_hash(frame,y),fit_seconds=fit,inference_ms_per_row=ms)
 if kind=='amount':
  err=p-y;den=np.abs(y)+np.abs(p);wet=y>=.1;r.update(MAE=float(np.abs(err).mean()),RMSE=float(np.sqrt((err**2).mean())),R2=float(1-(err**2).sum()/((y-y.mean())**2).sum()),sMAPE=float(np.divide(200*np.abs(err),den,out=np.zeros_like(den),where=den>0).mean()),wet_MAE=float(np.abs(err[wet]).mean()) if wet.any() else None,bias=float(err.mean()))
 else:
  y=y.astype(int);alert=p>=th;tp=int(((y==1)&alert).sum());fp=int(((y==0)&alert).sum());fn=int(((y==1)&~alert).sum());tn=int(((y==0)&~alert).sum());r.update(threshold=th,TP=tp,FP=fp,FN=fn,TN=tn,POD=tp/(tp+fn),FAR=fp/(tp+fp) if tp+fp else None,CSI=tp/(tp+fp+fn),F1=2*tp/(2*tp+fp+fn),AP=float(average_precision_score(y,p)),Brier=float(brier_score_loss(y,p)),ROC_AUC=float(roc_auc_score(y,p)))
 metrics.append(r);d=frame[['STN','time']].copy();d['actual']=y;d['prediction']=p
 if kind=='event':d['alert']=p>=th
 d.to_csv(OUT/f'{model}_{variant}_{kind}_{target}.csv.gz',index=False)
metrics=[];history={};summaries=[];corrections=[];vtruth=yall[indices[1]];ttruth=yall[indices[2]];vf=truth.iloc[indices[1]];tf=truth.iloc[indices[2]]
runtime=dict(actual_device=str(device),hardware=torch.cuda.get_device_name(0) if GPU else 'CPU',python=platform.python_version(),torch=str(torch.__version__),seed=SEED,max_epochs=20,patience=4,split_dates=metadata['dates'],horizons_minutes=HORIZONS,correction='validation-only nonnegative slope clip[.25,4] for amount; maximum-accumulate across horizons for probability and amount; validation F1 thresholds; no test fit',inputs=metadata,labels_sha256=hashlib.sha256(args.truth.read_bytes()).hexdigest());(OUT/'실행조건.json').write_text(json.dumps(runtime,ensure_ascii=False,indent=2))
for name in ['U-Net']:
 random.seed(SEED);np.random.seed(SEED);torch.manual_seed(SEED);torch.cuda.manual_seed_all(SEED);torch.backends.cudnn.benchmark=False;torch.backends.cudnn.deterministic=True;model=Fusion(name).to(device);opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.001);best=float('inf');stale=0;hist=[];start=time.perf_counter();print('TRAIN_START',name,'DEVICE',device,flush=True)
 for epoch in range(1,21):
  model.train();total=n=0
  for x,t,y,i in loader(0,True):
   x,t,y=x.to(device),t.to(device),y.to(device);opt.zero_grad(set_to_none=True);loss=objective(model(x,t),y);assert torch.isfinite(loss);loss.backward();nn.utils.clip_grad_norm_(model.parameters(),5);opt.step();total+=float(loss.detach())*len(x);n+=len(x)
  model.eval();vl=vn=0
  with torch.no_grad():
   for x,t,y,i in loader(1):
    x,t,y=x.to(device),t.to(device),y.to(device);vl+=float(objective(model(x,t),y))*len(x);vn+=len(x)
  vl/=vn;hist.append(dict(epoch=epoch,train_loss=total/n,validation_loss=vl,seconds=time.perf_counter()-start));print('EPOCH',name,epoch,'val',round(vl,6),'sec',round(time.perf_counter()-start,1),flush=True)
  if vl<best-1e-5:best=vl;state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()};best_epoch=epoch;stale=0
  else:stale+=1
  if stale>=4:break
 fit=time.perf_counter()-start;model.load_state_dict(state);vp,_=infer(model,1);tp,sec=infer(model,2);rv=np.zeros((len(vp),NH));rt=np.zeros((len(tp),NH));lv=rv.copy();lt=rt.copy();av=rv.copy();at=rt.copy();scales=[];cals=[]
 for j,h in enumerate(HORIZONS):
  mr=vtruth[:,j]>=0;ml=vtruth[:,j+NH]>=0;v,t,c=calibrate(vp[mr,j,1],tp[:,j,1],vtruth[mr,j]>=.1);rmodel=LogisticRegression(C=1,max_iter=500).fit(vp[mr,j,1].reshape(-1,1),(vtruth[mr,j]>=.1).astype(int));rv[:,j]=rmodel.predict_proba(vp[:,j,1].reshape(-1,1))[:,1];rt[:,j]=t;v,t,lc=calibrate(vp[ml,j,0],tp[:,j,0],vtruth[ml,j+NH]);lmodel=LogisticRegression(C=1,max_iter=500).fit(vp[ml,j,0].reshape(-1,1),vtruth[ml,j+NH].astype(int));lv[:,j]=lmodel.predict_proba(vp[:,j,0].reshape(-1,1))[:,1];lt[:,j]=t;av[:,j]=rv[:,j]*np.expm1(np.minimum(np.log(501),np.logaddexp(0,vp[:,j,2])));at[:,j]=rt[:,j]*np.expm1(np.minimum(np.log(501),np.logaddexp(0,tp[:,j,2])));scale=float(np.clip(np.dot(av[mr,j],vtruth[mr,j])/max(np.dot(av[mr,j],av[mr,j]),1e-12),.25,4));scales.append(scale);cals.append(dict(minutes=h,rain=c,lightning=lc,amount_scale=scale))
 cv=np.maximum.accumulate(rv,axis=1);ct=np.maximum.accumulate(rt,axis=1);clv=np.maximum.accumulate(lv,axis=1);clt=np.maximum.accumulate(lt,axis=1);cav=np.maximum.accumulate(av*np.array(scales),axis=1);cat=np.maximum.accumulate(at*np.array(scales),axis=1)
 for variant,(rainv,raint,lgtv,lgtt,amountv,amountt) in [('raw',(rv,rt,lv,lt,av,at)),('corrected',(cv,ct,clv,clt,cav,cat))]:
  for j,h in enumerate(HORIZONS):
   mr=ttruth[:,j]>=0;ml=ttruth[:,j+NH]>=0;vr=vtruth[:,j]>=0;vl=vtruth[:,j+NH]>=0;target={30:'강수30분',60:'강수1시간',120:'강수2시간',180:'강수3시간',240:'강수4시간'}[h];measure(name,variant,'amount',target,tf.loc[mr],ttruth[mr,j],amountt[mr,j],fit=fit,ms=sec*1000/len(tf));measure(name,variant,'event',target,tf.loc[mr],(ttruth[mr,j]>=.1).astype(int),raint[mr,j],threshold(vtruth[vr,j]>=.1,rainv[vr,j]),fit,sec*1000/len(tf));measure(name,variant,'event',f'낙뢰{h}분50km',tf.loc[ml],ttruth[ml,j+NH],lgtt[ml,j],threshold(vtruth[vl,j+NH],lgtv[vl,j]),fit,sec*1000/len(tf))
 torch.save(dict(kind=name,state_dict=state,calibrators=cals,scales=scales,metadata=runtime),OUT/(name+'.pt'));history[name]=hist;summaries.append(dict(model=name,best_epoch=best_epoch,fit_seconds=fit,inference_seconds=sec,parameters=sum(p.numel() for p in model.parameters())));corrections.append(dict(model=name,validation_amount_scales=scales,calibrators=cals));(OUT/'지표.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2));(OUT/'학습이력.json').write_text(json.dumps(history,ensure_ascii=False,indent=2));(OUT/'모델요약.json').write_text(json.dumps(summaries,ensure_ascii=False,indent=2));(OUT/'보정계수.json').write_text(json.dumps(corrections,ensure_ascii=False,indent=2));print('MODEL_DONE',name,'METRICS',len(metrics),flush=True);del model;torch.cuda.empty_cache()
with zipfile.ZipFile(ROOT/'3시간포함_측정결과.zip','w',zipfile.ZIP_DEFLATED) as z:
 for p in OUT.iterdir():z.write(p,p.name)
print('ALL_DONE',len(metrics),'METRICS',str(ROOT/'3시간포함_측정결과.zip'),flush=True)
