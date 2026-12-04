# BEGIN: jeraldinekr-max additional20 frozen-test training comparison
import os
os.environ.setdefault('OMP_NUM_THREADS','2')
os.environ.setdefault('OPENBLAS_NUM_THREADS','2')
import hashlib,json,pathlib,time
import joblib
import numpy as np
import pandas as pd
from scipy.special import expit,logit
from sklearn.base import clone
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score,precision_recall_curve
from threadpoolctl import threadpool_limits
from frozen_inference import predict_bundle,project
from extract_features import extract,HERE,OUT


def metrics(y,p,threshold):
    pred=p>=threshold;y=y.astype(bool)
    tp,fp,fn,tn=(int(x.sum()) for x in (y&pred,~y&pred,y&~pred,~y&~pred))
    ratio=lambda a,b:a/b if b else None
    return dict(n=len(y),positive=int(y.sum()),threshold=float(threshold),TP=tp,FP=fp,FN=fn,TN=tn,
                POD=ratio(tp,tp+fn),FAR=ratio(fp,tp+fp),CSI=ratio(tp,tp+fp+fn),
                AP=float(average_precision_score(y,p)) if y.any() else None,Brier=float(np.mean((p-y.astype(float))**2)))


def threshold_for_f1(y,p):
    precision,recall,thresholds=precision_recall_curve(y,p)
    f=2*precision[:-1]*recall[:-1]/np.maximum(precision[:-1]+recall[:-1],1e-15)
    return float(thresholds[np.argmax(f)])


def main():
    manifest=json.loads((HERE/'input-manifest.json').read_text())
    for name,sha in manifest['assets'].items():assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==sha
    baseline=joblib.load(HERE/'frozen-model.joblib')
    fixture=np.load(HERE/'model-parity-fixture.npz')
    np.testing.assert_allclose(predict_bundle(baseline,pd.DataFrame(fixture['x'],columns=baseline['features'])),fixture['expected'],rtol=1e-7,atol=1e-7)
    additional=extract()
    old=pd.read_parquet(HERE/'old-learning.parquet');old['date']=old.time.dt.strftime('%Y-%m-%d')
    record=json.loads((HERE/'baseline-training-record.json').read_text())
    selected=json.loads((HERE/'selected20.json').read_text())['dates']
    added_train=[r['date'] for r in selected if r['planned_role']=='training_candidate']
    added_validation=[r['date'] for r in selected if r['planned_role']=='validation_candidate']
    assert len(added_train)==12 and len(added_validation)==8
    train=pd.concat([old[old.date.isin(record['train_dates'])],additional[additional.date.isin(added_train)]],ignore_index=True)
    validation=pd.concat([old[old.date.isin(record['validation_dates'])],additional[additional.date.isin(added_validation)]],ignore_index=True)
    test=old[old.date.isin(record['test_dates'])].copy()
    train=train.sort_values(['time','STN']);validation=validation.sort_values(['time','STN']);test=test.sort_values(['time','STN'])
    train_dates=set(train.date);validation_dates=set(validation.date);test_dates=set(test.date)
    assert not(train_dates&validation_dates or train_dates&test_dates or validation_dates&test_dates)
    assert test_dates==set(record['test_dates'])
    assert max(train_dates|validation_dates)<min(test_dates)
    features=baseline['features'];targets=baseline['target_order']
    xtrain=train[features].to_numpy(dtype='float32');xvalidation=validation[features].to_numpy(dtype='float32');xtest=test[features].to_numpy(dtype='float32')
    ytrain=np.column_stack([train['y6_'+t].to_numpy(dtype='int8') for t in targets])
    yvalidation=np.column_stack([validation['y6_'+t].to_numpy(dtype='int8') for t in targets])
    ytest=np.column_stack([test['y6_'+t].to_numpy(dtype='int8') for t in targets])
    original=predict_bundle(baseline,test)
    for j,target in enumerate(targets):
        check=metrics(ytest[:,j],original[:,j],baseline['thresholds'][j])
        for k in ('n','positive','TP','FP','FN','TN'):assert check[k]==record['targets'][target]['test'][k],(target,k)
    heads={};calibrators=[];rawv=np.zeros((len(validation),6));rawe=np.zeros((len(test),6))
    for j,target in enumerate(targets):
        assert len(np.unique(ytrain[:,j]))==len(np.unique(yvalidation[:,j]))==2
        heads[target]=[];vp=[];ep=[]
        for template in baseline['heads'][target]:
            model=clone(template);started=time.monotonic();model.fit(xtrain,ytrain[:,j])
            heads[target].append(model);vp.append(model.predict_proba(xvalidation)[:,1]);ep.append(model.predict_proba(xtest)[:,1])
            print('FIT',target,type(model.steps[-1][1]).__name__,round(time.monotonic()-started,2),flush=True)
        rawv[:,j]=np.mean(vp,axis=0);rawe[:,j]=np.mean(ep,axis=0)
        fitted=LogisticRegression(C=1,max_iter=500).fit(logit(np.clip(rawv[:,j],1e-5,1-1e-5)).reshape(-1,1),yvalidation[:,j])
        calibrators.append(dict(slope=float(fitted.coef_[0,0]),intercept=float(fitted.intercept_[0]),fit_split='expanded_validation_only'))
        (OUT/'training-progress.json').write_text(json.dumps(dict(completed_targets=targets[:j+1],training_rows=len(train),validation_rows=len(validation),test_rows=len(test)),indent=2))
    cv=np.column_stack([expit(c['slope']*logit(np.clip(rawv[:,j],1e-5,1-1e-5))+c['intercept']) for j,c in enumerate(calibrators)])
    ce=np.column_stack([expit(c['slope']*logit(np.clip(rawe[:,j],1e-5,1-1e-5))+c['intercept']) for j,c in enumerate(calibrators)])
    pv,pe=project(cv),project(ce)
    thresholds=[threshold_for_f1(yvalidation[:,j],pv[:,j]) for j in range(6)]
    candidate=dict(heads=heads,features=features,calibrators=calibrators,target_order=targets,thresholds=thresholds,
        experimental=True,operational_probability_approved=False,predict_function='frozen_inference.predict_bundle',
        scope='Original8train+12additionaltrain days; original2validation+8additionalvalidation days; fixed original4test days; noCPTP')
    joblib.dump(candidate,OUT/'candidate-six-head-ensemble.joblib',compress=3)
    reloaded=joblib.load(OUT/'candidate-six-head-ensemble.joblib')
    replay=predict_bundle(reloaded,test)
    np.testing.assert_allclose(replay,pe,rtol=1e-7,atol=1e-7)
    results={};flat=[];daily=[]
    predictions=test[['STN','time','longitude','latitude']].copy()
    for j,target in enumerate(targets):
        variants=dict(ExistingEnsemble=metrics(ytest[:,j],original[:,j],baseline['thresholds'][j]),
            Additional20Ensemble=metrics(ytest[:,j],pe[:,j],thresholds[j]),
            Additional20AtOldThreshold=metrics(ytest[:,j],pe[:,j],baseline['thresholds'][j]))
        before=original[:,j]>=baseline['thresholds'][j];after=pe[:,j]>=thresholds[j];actual=ytest[:,j].astype(bool)
        results[target]=dict(test=variants,validation=metrics(yvalidation[:,j],pv[:,j],thresholds[j]),
            paired_changes=dict(false_alarms_removed=int(np.sum(~actual&before&~after)),false_alarms_added=int(np.sum(~actual&~before&after)),
                                hits_added=int(np.sum(actual&~before&after)),hits_lost=int(np.sum(actual&before&~after))))
        for name,m in variants.items():flat.append(dict(target=target,model=name,**m))
        for day in sorted(test_dates):
            mask=test.date.to_numpy()==day
            for name,p,threshold in [('ExistingEnsemble',original[:,j],baseline['thresholds'][j]),('Additional20Ensemble',pe[:,j],thresholds[j])]:
                daily.append(dict(date=day,target=target,model=name,**metrics(ytest[mask,j],p[mask],threshold)))
        predictions['actual_'+target]=ytest[:,j]
        predictions['existing_'+target]=original[:,j];predictions['additional20_'+target]=pe[:,j]
    predictions.to_csv(OUT/'paired-test-predictions.csv.gz',index=False)
    pd.DataFrame(flat).to_csv(OUT/'comparison.csv',index=False)
    pd.DataFrame(daily).to_csv(OUT/'per-day-comparison.csv',index=False)
    np.savez_compressed(OUT/'test-predictions.npz',labels=ytest,existing=original,candidate=pe,validation=pv,validation_labels=yvalidation)
    provenance=dict(protocol=json.loads((HERE/'protocol.json').read_text()),
        original_model_sha256=hashlib.sha256((HERE/'frozen-model.joblib').read_bytes()).hexdigest(),
        candidate_model_sha256=hashlib.sha256((OUT/'candidate-six-head-ensemble.joblib').read_bytes()).hexdigest(),
        original_record_test_reproduced=True,candidate_reload_parity=True,
        cohort={name:dict(rows=len(d),dates=sorted(d.date.unique()),stations=int(d.STN.nunique())) for name,d in [('train',train),('validation',validation),('test',test)]},
        original_train_days=record['train_dates'],added_train_days=added_train,added_validation_days=added_validation,
        unchanged_test_rows=len(test),results=results,source_manifest=manifest)
    (OUT/'results.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
    print('RESULT',json.dumps(provenance),flush=True)
    for name,sha in manifest['assets'].items():assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==sha


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
# END: jeraldinekr-max additional20 frozen-test training comparison
