"""Bounded CPU fine-tuning candidates; never overwrite the approved package."""
import io,json,copy
import numpy as np
import pandas as pd
import torch
from torch.nn import functional as F
from selected_rain_runtime import configuration,load_package
from selected_rain_unet import load_checkpoint
from airport_registry import BY_ID

def run(result,out,surface,store,config,retrain):
    folder=config['review_folder_id']
    name='unet-learning-buffer.npz'
    manifest,paths=load_package(configuration())
    version=manifest['version']
    with np.load(out/'selected-rain-inputs.npz',allow_pickle=False) as d:
        radar=np.round(d['radar']*255).astype('uint8')
        tab=d['tab'].astype('float32')
        st=d['stations'].astype('int64')
    now=pd.Timestamp(result['prediction_time']).tz_localize(None)
    stamp=now.value
    raw=store.read(folder,name)
    data=None
    if raw:
        with np.load(io.BytesIO(raw),allow_pickle=False) as d:
            if str(d['version'].item())==version: data={k:d[k] for k in ('radar','tab','st','time','y')}
    fresh=dict(radar=radar,tab=tab,st=st,time=np.full(len(st),stamp,dtype='int64'),y=np.full((len(st),3),np.nan,dtype='float32'))
    if data is None: data=fresh
    elif stamp not in data['time']: data={k:np.concatenate([data[k],fresh[k]]) for k in fresh}
    s=surface.set_index(['STN','time'])['RN']
    for i in range(len(data['st'])):
        t=pd.Timestamp(data['time'][i])
        station=BY_ID[str(data['st'][i])]['surface_aux_station']
        for j,h in enumerate((1,2,3)):
            if np.isfinite(data['y'][i,j]) or t+pd.Timedelta(hours=h,minutes=10)>now: continue
            keys=pd.MultiIndex.from_tuples([(station,t+pd.Timedelta(hours=k)) for k in range(1,h+1)])
            v=s.reindex(keys).to_numpy()
            if np.isfinite(v).all() and (v>=0).all(): data['y'][i,j]=v.sum()
    # Bound checkpoint growth; retain recent samples and a deterministic older replay sample.
    if len(data['st'])>1008:
        n=len(data['st']); old=np.linspace(0,n-505,504,dtype=int)
        keep=np.r_[old,np.arange(n-504,n)]
        data={k:v[keep] for k,v in data.items()}
    buf=io.BytesIO(); np.savez_compressed(buf,version=version,**data)
    if buf.tell()>24*1024**2: return {'status':'buffer_size_limit'}
    store.write(folder,name,buf.getvalue(),replace=True,kind='derived-training-state')
    if not retrain: return {'status':'scheduled_daily','rows':len(data['st'])}
    torch.set_num_threads(2); torch.manual_seed(23)
    report={}
    for key in ('unet_1_2h','unet_3h'):
        base,horizons,calibrators=load_checkpoint(paths[key])
        model=copy.deepcopy(base)
        wanted=[h for h in (60,120,180) if h in horizons and (h==180)==(key=='unet_3h')]
        if not wanted: continue
        ids=[h//60-1 for h in wanted]
        valid=np.isfinite(data['y'][:,ids]).all(axis=1)
        ix=np.flatnonzero(valid)
        days=pd.to_datetime(data['time'][ix]).normalize()
        unique=sorted(days.unique())
        if len(unique)<4: report[key]={'status':'waiting_for_labels','rows':len(ix)}; continue
        boundary=pd.Timestamp(unique[-3]).value
        ix=ix[data['time'][ix]+3*3600*10**9<boundary]
        if len(ix)<24 or any(len(np.unique(data['y'][ix,j]>=.1))<2 for j in ids):
            report[key]={'status':'waiting_for_diverse_training','rows':len(ix)}; continue
        candidate_name=key+'-nightly-candidate.pt'
        previous=store.read(folder,candidate_name)
        if previous:
            ck=torch.load(io.BytesIO(previous),map_location='cpu',weights_only=True)
            if ck.get('base_version')==version: model.load_state_dict(ck['state_dict'],strict=True)
        model.train()
        optimizer=torch.optim.AdamW(model.parameters(),lr=1e-5)
        for batch in np.array_split(np.random.default_rng(23).permutation(ix),max(1,int(np.ceil(len(ix)/16)))):
            x=torch.from_numpy(data['radar'][batch].astype('float32')/255)
            t=torch.from_numpy(data['tab'][batch])
            logits=model(x,t); loss=0
            for h,j in zip(wanted,ids):
                z=logits[:,horizons.index(h)]
                y=torch.from_numpy(data['y'][batch,j]); wet=(y>=.1).float()
                p=torch.sigmoid(z[:,1])
                amount=p*torch.expm1(torch.clamp(F.softplus(z[:,2]),max=float(np.log(501))))
                loss=loss+F.binary_cross_entropy_with_logits(z[:,1],wet)+F.smooth_l1_loss(torch.log1p(amount),torch.log1p(y))
            optimizer.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1.); optimizer.step()
        buf=io.BytesIO(); torch.save(dict(base_version=version,state_dict=model.state_dict(),horizons=horizons),buf)
        store.write(folder,candidate_name,buf.getvalue(),replace=True,kind='unverified-candidate')
        report[key]={'status':'trained_candidate_not_promoted','rows':len(ix),'epochs':1}
    return report
