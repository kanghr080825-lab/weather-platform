from pathlib import Path
import json,time,ast,hashlib
import numpy as np,pandas as pd,joblib
from scipy.special import expit,logit
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier,HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

def factory(name):
 imp=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
 if name=='LogisticRegression':return make_pipeline(imp,StandardScaler(),LogisticRegression(max_iter=400,tol=.001))
 if name=='RandomForest':return make_pipeline(imp,RandomForestClassifier(n_estimators=80,max_depth=14,min_samples_leaf=20,n_jobs=2,random_state=23))
 return make_pipeline(imp,HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=40,learning_rate=.08,l2_regularization=1,max_bins=63,early_stopping=False,random_state=23))

def main():
 R=Path(__file__).resolve().parents[2];W=R/'work/common_airport_inputs';O=R/'outputs/lightning_common_comparison_20261202';started=time.time()
 meta=json.loads((W/'metadata.json').read_text(encoding='utf-8'));labels=pd.read_csv(W/'labels.csv');x=np.load(W/'features.npy')[:,:174];y=np.load(W/'targets.npy');tr=labels.split.to_numpy()==0;va=labels.split.to_numpy()==1
 # Reuse the exact saved legacy six-head spatial/30-to-60min projection algorithm.
 live=Path(r'C:\Users\USER\Documents\ChatGPT\기상 플렛폼\forecast-horizons-20261125\experiments\prediction-ui\live')
 tree=ast.parse((live/'inference.py').read_text(encoding='utf-8'));ns=dict(np=np)
 exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ['constraints','project']],type_ignores=[]),'legacy_project','exec'),ns)
 models={};cals={};allp={};notes=[]
 with threadpool_limits(2):
  for j,h in enumerate(meta['horizons']):
   for b in ([0,1,2] if h in [30,60] else [2]):
    yy=y[:,j,b];pred=[];ms=[]
    for name in ['LogisticRegression','RandomForest','HistGradientBoosting']:
     if len(np.unique(yy[tr]))<2:
      model=None;pr=np.full(len(yy),float(yy[tr].mean()));notes.append(dict(minutes=h,band=b,constant_training_label=True))
     else:model=factory(name);model.fit(x[tr],yy[tr]);pr=model.predict_proba(x)[:,1]
     ms.append(model);pred.append(pr)
    raw=np.mean(pred,axis=0);z=logit(np.clip(raw,1e-5,1-1e-5))
    if len(np.unique(yy[va]))==2:
     cal=LogisticRegression(C=1,max_iter=500).fit(z[va,None],yy[va]);p=cal.predict_proba(z[:,None])[:,1]
    else:cal=None;p=raw;notes.append(dict(minutes=h,band=b,validation_single_class_no_calibration=True))
    models[f'{h}_{b}']=ms;cals[f'{h}_{b}']=cal;allp[h,b]=p;print('ENSEMBLE_HEAD_DONE',h,b,flush=True)
 six=ns['project'](np.column_stack([allp[h,b] for h in [30,60] for b in [0,1,2]]))
 probability=np.maximum.accumulate(np.column_stack([six[:,2],six[:,5],allp[120,2],allp[180,2]]),axis=1)
 assert probability.shape==(len(labels),4) and np.isfinite(probability).all()
 np.save(W/'ensemble_probability.npy',probability)
 joblib.dump(dict(models=models,calibrators=cals,features=meta['features'],metadata=meta),O/'ensemble_refitted.joblib',compress=3)
 report=dict(method='Existing LogisticRegression/RandomForest/HistGB equal-average ensemble families and hyperparameters; validation sigmoid and legacy spatial projection; refit on common airport rows',horizon_extensions=[120,180],training_rows=int(tr.sum()),validation_rows=int(va.sum()),test_rows=int((labels.split==2).sum()),seconds=time.time()-started,notes=notes,dates=meta['dates'],probability_sha256=hashlib.sha256((W/'ensemble_probability.npy').read_bytes()).hexdigest())
 (O/'ensemble_training.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print('ENSEMBLE_COMPLETE',json.dumps(report),flush=True)

if __name__=='__main__':main()
