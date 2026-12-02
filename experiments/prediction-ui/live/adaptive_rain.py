"""Independent daily selected-rain calibration using verified hourly ASOS truth.
30-minute truth is deliberately excluded until minute observations are available.
"""
import io,json
import numpy as np
import pandas as pd
from scipy.special import expit,logit
from scipy.optimize import minimize_scalar
from sklearn.metrics import brier_score_loss

def update(result,state,surface,store,config,retrain):
    folder=config['review_folder_id']
    name='selected-rain-adaptive.json'
    version=result.get('rain_model_selection_version')
    if not version: return {'status':'not_selected'}
    raw=store.read(folder,name)
    saved=json.loads(raw) if raw else {}
    if saved.get('version')!=version: saved={'version':version,'heads':{}}
    now=pd.Timestamp(result['prediction_time']).tz_localize(None)
    s=surface.set_index(['STN','time'])['RN']
    reports={}
    for h in (60,120,180):
        pcol,acol,ycol=[f'adaptive_rain_{h}_{k}' for k in ('p','a','truth')]
        for col in (pcol,acol,ycol):
            if col not in state: state[col]=np.nan
        pending=state[ycol].isna() & state[pcol].notna() & (state.time+pd.Timedelta(minutes=h+10)<=now)
        for i,row in state[pending].iterrows():
            keys=pd.MultiIndex.from_tuples([(row.STN,row.time+pd.Timedelta(hours=k)) for k in range(1,h//60+1)])
            values=s.reindex(keys).to_numpy()
            if np.isfinite(values).all() and (values>=0).all(): state.loc[i,ycol]=float(values.sum())
        head=saved['heads'].get(str(h),{'offset':0.,'scale':1.})
        threshold=float(next(iter(result['forecasts'].values()))[f'rain_threshold_{h}m'])
        def pred(d,offset): return expit(logit(np.clip(d[pcol].to_numpy(),1e-6,1-1e-6))+offset)
        def metrics(y,p):
            hit=p>=threshold; wet=y>=.1
            tp=int((hit&wet).sum()); fp=int((hit&~wet).sum()); fn=int((~hit&wet).sum())
            return (float(brier_score_loss(wet,p)),tp/max(1,tp+fp+fn),tp/max(1,tp+fn),fp/max(1,tp+fp))
        report={'status':'scheduled_daily'}
        if retrain:
            known=state.dropna(subset=[pcol,acol,ycol])
            days=sorted(known.time.dt.normalize().unique())
            report={'status':'waiting_for_validation'}
            if len(days)>=4:
                gate=known[known.time.dt.normalize().isin(days[-3:])]
                train=known[known.time+pd.Timedelta(minutes=h)<gate.time.min()]
                if len(train)>=24 and len(gate)>=200 and all(((d[ycol]>=.1).value_counts().reindex([False,True],fill_value=0)>=5).all() for d in (train,gate)):
                    opt=minimize_scalar(lambda v:brier_score_loss(train[ycol]>=.1,pred(train,v))+.001*v*v,bounds=(-2,2),method='bounded')
                    before=metrics(gate[ycol].to_numpy(),pred(gate,head['offset']))
                    after=metrics(gate[ycol].to_numpy(),pred(gate,float(opt.x)))
                    if opt.success and after[0]<before[0]-1e-6 and after[1]>=before[1] and after[2]>=before[2] and after[3]<=before[3]:
                        head['offset']=float(opt.x)
                        report['probability']='accepted'
                    else: report['probability']='rejected'
                    a=train[acol].to_numpy(); y=train[ycol].to_numpy()
                    scale=float(np.clip(np.dot(a,y)/max(1e-9,np.dot(a,a)),.5,2))
                    y=gate[ycol].to_numpy(); a=gate[acol].to_numpy()
                    old=a*head['scale']; new=a*scale
                    if np.mean((new-y)**2)<np.mean((old-y)**2)-1e-6 and np.mean(abs(new-y))<=np.mean(abs(old-y)):
                        head['scale']=scale
                        report['amount']='accepted'
                    else: report['amount']='rejected'
                    report['status']='evaluated'
        saved['heads'][str(h)]=head
        for f in result['forecasts'].values():
            p=float(f[f'rain_probability_{h}m']); a=float(f[f'rain_amount_mm_{h}m'])
            mask=(state.STN==int(f['STN']))&(state.time==now)&state[pcol].isna()
            state.loc[mask,[pcol,acol]]=[p,a]
            if head['offset']:
                p=float(expit(logit(np.clip(p,1e-6,1-1e-6))+head['offset']))
            f[f'rain_probability_{h}m']=p
            f[f'rain_occurrence_{h}m']=bool(p>=threshold)
            f[f'rain_amount_mm_{h}m']=a*head['scale']
        reports[str(h)]=report
    store.write(folder,name,json.dumps(saved).encode(),'application/json',replace=True,kind='active-correction')
    return reports
