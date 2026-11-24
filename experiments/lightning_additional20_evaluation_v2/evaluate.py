# BEGIN: jeraldinekr-max saved additional20 model evaluation
"""Evaluate the preserved trained candidate via the exact deployed C-contiguous path."""
import os
os.environ.setdefault('OMP_NUM_THREADS','2')
os.environ.setdefault('OPENBLAS_NUM_THREADS','2')
import hashlib,json,pathlib,shutil,sys
import joblib
import numpy as np
import pandas as pd
from scipy.special import expit,logit
from threadpoolctl import threadpool_limits
V1=pathlib.Path(__file__).parents[1]/'lightning_additional20_v1'
sys.path.insert(0,str(V1))
from frozen_inference import predict_bundle,project
from train_compare import metrics


def main():
    source=pathlib.Path('input/trained');out=pathlib.Path('additional20-output');out.mkdir(exist_ok=False)
    for name in ['source-coverage.json','feature-summary.json','source-frame-audit.csv','row-coverage.csv','training-progress.json','additional-learning.parquet','additional-radar-features.parquet']:
        shutil.copyfile(source/name,out/name)
    candidate_path=source/'candidate-six-head-ensemble.joblib'
    trained_sha=hashlib.sha256(candidate_path.read_bytes()).hexdigest()
    shutil.copyfile(candidate_path,out/'candidate-six-head-ensemble.joblib')
    baseline=joblib.load(V1/'frozen-model.joblib');candidate=joblib.load(candidate_path)
    record=json.loads((V1/'baseline-training-record.json').read_text())
    old=pd.read_parquet(V1/'old-learning.parquet');old['date']=old.time.dt.strftime('%Y-%m-%d')
    additional=pd.read_parquet(source/'additional-learning.parquet')
    selected=json.loads((V1/'selected20.json').read_text())['dates']
    added_train=[r['date'] for r in selected if r['planned_role']=='training_candidate']
    added_validation=[r['date'] for r in selected if r['planned_role']=='validation_candidate']
    train=pd.concat([old[old.date.isin(record['train_dates'])],additional[additional.date.isin(added_train)]],ignore_index=True)
    validation=pd.concat([old[old.date.isin(record['validation_dates'])],additional[additional.date.isin(added_validation)]],ignore_index=True)
    test=old[old.date.isin(record['test_dates'])].sort_values(['time','STN']).copy()
    tr,va,te=(set(d.date) for d in (train,validation,test))
    assert not(tr&va or tr&te or va&te)
    assert te==set(record['test_dates']) and len(test)==7316
    assert candidate['features']==baseline['features'] and candidate['target_order']==baseline['target_order']
    targets=candidate['target_order']
    original=predict_bundle(baseline,test);expanded=predict_bundle(candidate,test)
    replay=predict_bundle(joblib.load(out/'candidate-six-head-ensemble.joblib'),test)
    np.testing.assert_allclose(replay,expanded,rtol=1e-12,atol=1e-12)
    assert hashlib.sha256((out/'candidate-six-head-ensemble.joblib').read_bytes()).hexdigest()==trained_sha
    # Reproduce the earlier array-layout discrepancy without changing weights/thresholds.
    xf=np.asfortranarray(test[candidate['features']].to_numpy(dtype='float32'))
    raw=np.column_stack([np.mean([m.predict_proba(xf)[:,1] for m in candidate['heads'][target]],axis=0) for target in targets])
    calibrated=np.column_stack([expit(c['slope']*logit(np.clip(raw[:,j],1e-5,1-1e-5))+c['intercept']) for j,c in enumerate(candidate['calibrators'])])
    legacy=project(calibrated)
    parity=dict(saved_model_sha256=trained_sha,exact_inference_reload_max_abs_error=float(np.max(np.abs(replay-expanded))),
        float32_C_vs_F_max_abs_error=float(np.max(np.abs(legacy-expanded))),
        C_vs_F_alert_differences={t:int(np.sum((legacy[:,j]>=candidate['thresholds'][j])!=(expanded[:,j]>=candidate['thresholds'][j]))) for j,t in enumerate(targets)},
        parameters_or_thresholds_changed=False,trained_source_run=45372080498)
    (out/'saved-model-parity.json').write_text(json.dumps(parity,indent=2))
    y=np.column_stack([test['y6_'+t].to_numpy(dtype='int8') for t in targets])
    results={};flat=[];daily=[];predictions=test[['STN','time','longitude','latitude']].copy()
    for j,target in enumerate(targets):
        variants=dict(ExistingEnsemble=metrics(y[:,j],original[:,j],baseline['thresholds'][j]),
            Additional20Ensemble=metrics(y[:,j],expanded[:,j],candidate['thresholds'][j]),
            Additional20AtOldThreshold=metrics(y[:,j],expanded[:,j],baseline['thresholds'][j]))
        for k in ('n','positive','TP','FP','FN','TN'):assert variants['ExistingEnsemble'][k]==record['targets'][target]['test'][k]
        actual=y[:,j].astype(bool);before=original[:,j]>=baseline['thresholds'][j];after=expanded[:,j]>=candidate['thresholds'][j]
        results[target]=dict(test=variants,paired_changes=dict(false_alarms_removed=int(np.sum(~actual&before&~after)),
            false_alarms_added=int(np.sum(~actual&~before&after)),hits_added=int(np.sum(actual&~before&after)),hits_lost=int(np.sum(actual&before&~after))))
        for name,m in variants.items():flat.append(dict(target=target,model=name,**m))
        for day in sorted(te):
            mask=test.date.to_numpy()==day
            for name,p,threshold in [('ExistingEnsemble',original[:,j],baseline['thresholds'][j]),('Additional20Ensemble',expanded[:,j],candidate['thresholds'][j])]:
                daily.append(dict(date=day,target=target,model=name,**metrics(y[mask,j],p[mask],threshold)))
        predictions['actual_'+target]=y[:,j];predictions['existing_'+target]=original[:,j];predictions['additional20_'+target]=expanded[:,j]
    predictions.to_csv(out/'paired-test-predictions.csv.gz',index=False)
    pd.DataFrame(flat).to_csv(out/'comparison.csv',index=False);pd.DataFrame(daily).to_csv(out/'per-day-comparison.csv',index=False)
    np.savez_compressed(out/'test-predictions.npz',labels=y,existing=original,candidate=expanded)
    protocol=json.loads((V1/'protocol.json').read_text());protocol['evaluation_path']='Exact saved-model deployed C-contiguous inference; original trained candidate bytes and all thresholds preserved.'
    result=dict(protocol=protocol,original_model_sha256=hashlib.sha256((V1/'frozen-model.joblib').read_bytes()).hexdigest(),candidate_model_sha256=trained_sha,
        original_record_test_reproduced=True,candidate_reload_parity=True,
        cohort={name:dict(rows=len(d),dates=sorted(d.date.unique()),stations=int(d.STN.nunique())) for name,d in [('train',train),('validation',validation),('test',test)]},
        original_train_days=record['train_dates'],added_train_days=added_train,added_validation_days=added_validation,unchanged_test_rows=len(test),
        results=results,source_manifest=json.loads((V1/'input-manifest.json').read_text()),saved_model_parity=parity,trained_source_run=45372080498)
    (out/'results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('RESULT',json.dumps(result),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):main()
# END: jeraldinekr-max saved additional20 model evaluation
