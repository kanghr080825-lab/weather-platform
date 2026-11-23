"""Explicit feature allowlist; paired temporal ablation, no legacy files changed."""
import argparse
import json
from pathlib import Path
import shutil
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, confusion_matrix, precision_recall_curve, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from adapter import align, decode_grib, targets, utc


def save_versioned(path, content):
    """Keep current artifact plus at most five previous versions per filename."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.parent / 'backups'; backup.mkdir(exist_ok=True)
    if path.exists():
        # Revision order must survive wall-clock adjustments on Windows.
        previous = list(backup.glob(path.name+'.*'))
        revisions = [int(p.name.rsplit('.',1)[-1]) for p in previous if p.name.rsplit('.',1)[-1].isdigit()]
        revision = max(revisions, default=0)+1
        shutil.copy2(path, backup / (path.name+f'.{revision:020d}'))
    path.write_text(content.replace('\r\n','\n'), encoding='utf-8', newline='\n')
    for old in sorted(backup.glob(path.name+'.*'), reverse=True)[5:]:
        old.unlink()


def score(y, p, threshold):
    tn, fp, fn, tp = confusion_matrix(y,p>=threshold,labels=[0,1]).ravel()
    return dict(n=len(y),positive=int(y.sum()),AP=float(average_precision_score(y,p)),
        ROC_AUC=float(roc_auc_score(y,p)),Brier=float(brier_score_loss(y,p)),
        threshold=float(threshold),POD=float(tp/max(tp+fn,1)),FAR=float(fp/max(tp+fp,1)),
        CSI=float(tp/max(tp+fp+fn,1)))


def compare(frame, baseline, train_end, validation_end):
    """Four independent binary tasks; shared rows and purged chronological splits.

    Existing fitted models have incompatible feature schemas: retrain the same
    logistic-regression family as legacy benchmark, never append to fitted weights.
    """
    if not baseline or len(set(baseline))!=len(baseline): raise ValueError('Unique baseline feature allowlist required')
    if any(c.startswith(('gfs_','y_')) or c in ('time','site_id','label_end') for c in baseline):
        raise ValueError('Baseline contains GFS, target or metadata')
    if any(c not in frame or not pd.api.types.is_numeric_dtype(frame[c]) for c in baseline):
        raise ValueError('Baseline must contain existing numeric features')
    a,b = utc(train_end),utc(validation_end)
    if a>=b: raise ValueError('Invalid split boundaries')
    time = frame.time.map(utc)
    if frame.duplicated(['site_id','time']).any(): raise ValueError('Duplicate site-time rows')
    gfs = [c for c in frame if c.startswith('gfs_')]
    raw_gfs = [c for c in gfs if not c.endswith(('_missing','_valid_offset_min','_cycle_age_min')) and c!='gfs_APCP_interval_hours']
    report = dict(status='experimental',split=dict(train_end=str(a),validation_end=str(b)),tasks={})
    for kind in ('rain','lightning'):
        for minutes in (30,60):
            target=f'y_{kind}_{minutes}'
            result={}; report['tasks'][target]=result
            if target not in frame:
                result.update(status='blocked',reason='No separate truth labels'); continue
            known=frame[target].notna()
            if not frame.loc[known,target].isin([0,1]).all(): raise ValueError('Binary labels required')
            end=time+pd.Timedelta(minutes=minutes)
            masks=[known&(end<=a),known&(time>a)&(end<=b),known&(time>b)]
            counts=[int(m.sum()) for m in masks]; result['counts']=counts
            result['gfs_covered_rows']=int(frame.loc[known,raw_gfs].notna().any(axis=1).sum()) if raw_gfs else 0
            if any(frame.loc[m,target].nunique()!=2 for m in masks):
                result.update(status='blocked',reason='Each temporal split needs both classes'); continue
            if not raw_gfs or any(not frame.loc[m,raw_gfs].notna().any(axis=1).any() for m in masks):
                result.update(status='blocked',reason='No usable GFS in one or more temporal splits'); continue
            for variant,features in [('without_gfs',baseline),('with_gfs',baseline+gfs)]:
                model=make_pipeline(SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True),StandardScaler(),LogisticRegression(max_iter=1000,random_state=23))
                tr,va,te=[frame.loc[m] for m in masks]
                model.fit(tr[features],tr[target])
                pv=model.predict_proba(va[features])[:,1]; pt=model.predict_proba(te[features])[:,1]
                pr,re,thresholds=precision_recall_curve(va[target],pv)
                f=2*pr[:-1]*re[:-1]/np.maximum(pr[:-1]+re[:-1],1e-15)
                threshold=thresholds[int(np.argmax(f))]
                result[variant]=dict(validation=score(va[target],pv,threshold),test=score(te[target],pt,threshold),features=features)
            result['test_AP_delta']=result['with_gfs']['test']['AP']-result['without_gfs']['test']['AP']
            result['status']='complete'
    return report


def build(anchors, observations, labels, grib_dir):
    sites=anchors[['site_id','latitude','longitude']].drop_duplicates()
    if sites.site_id.duplicated().any(): raise ValueError('Station relocation requires separate site identities')
    parts=[]; inventories={}
    for path in sorted(Path(grib_dir).glob('*.grib2')):
        part,inventory=decode_grib(path,sites); parts.append(part); inventories[path.name]=inventory
    gfs=pd.concat(parts,ignore_index=True) if parts else pd.DataFrame()
    features=align(anchors,gfs,observations)
    truth=targets(anchors,labels)
    for c in truth:
        if c.startswith('y_'): features[c]=truth[c].to_numpy()
    return features, inventories


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--anchors',required=True); p.add_argument('--observations',required=True)
    p.add_argument('--labels',required=True); p.add_argument('--grib-dir',required=True)
    p.add_argument('--baseline',required=True,help='Comma-separated numeric feature allowlist')
    p.add_argument('--train-end',required=True); p.add_argument('--validation-end',required=True)
    p.add_argument('--output',default='data/experiment')
    a=p.parse_args(); output=Path(a.output)
    anchors=pd.read_csv(a.anchors,dtype={'site_id':str})
    if any(c.startswith(('y_','gfs_')) for c in anchors): raise ValueError('Anchors must not contain prejoined labels/GFS')
    observations=pd.read_csv(a.observations); labels=pd.read_csv(a.labels,dtype={'site_id':str})
    frame,inventory=build(anchors,observations,labels,a.grib_dir)
    report=compare(frame,a.baseline.split(','),a.train_end,a.validation_end)
    report['inventory']=inventory
    save_versioned(output/'features.csv',frame.to_csv(index=False))
    save_versioned(output/'comparison.json',json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({k:v['status'] for k,v in report['tasks'].items()}))


if __name__=='__main__': main()
