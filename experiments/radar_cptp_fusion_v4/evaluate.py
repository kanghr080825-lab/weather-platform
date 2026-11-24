"""Three-valued detection: an unobserved cell is never evidence of absence."""
import csv
import hashlib
import json
import math
from pathlib import Path

ORIENTATIONS=('north_up','south_up')
MODELS=('M1','M2','M3','M4')


def conjunction(a,b):
    if a is False or b is False:
        return False
    return True if a is True and b is True else None


def detect(frames,orientation,threshold):
    field=f'{orientation}_ge{threshold}_cells'
    if any(not r.get('error') and int(r.get(field) or 0)>0 for r in frames):
        return True
    if len(frames)==72 and len({r['timestamp_kst'] for r in frames})==72 and all(
            not r.get('error') and r[orientation+'_roi_complete']=='True' for r in frames):
        return False
    return None


def metrics(rows,orientation,model):
    counts=dict(TP=0,FP=0,FN=0,TN=0)
    for row in rows:
        actual,pred=row['actual'],row[orientation][model]
        assert type(actual) is bool and type(pred) is bool
        counts['TP' if actual and pred else 'FP' if pred else 'FN' if actual else 'TN']+=1
    tp,fp,fn=counts['TP'],counts['FP'],counts['FN']
    ratio=lambda a,b:a/b if b else None
    return dict(n=len(rows),days=[r['date'] for r in rows],**counts,
                POD=ratio(tp,tp+fn),FAR=ratio(fp,tp+fp),CSI=ratio(tp,tp+fp+fn))


def main():
    out=Path('fusion-v4-output');out.mkdir(exist_ok=False)
    folder=Path('input/v3')
    frames=list(csv.DictReader((folder/'radar-frames-40-45-50.csv').open()))
    labels=list(csv.DictReader((folder/'monthly-cptp-labels.csv').open()))
    cp={r['date']:r for r in labels}
    assert len(cp)==len(labels)==31
    assert len({r['timestamp_kst'] for r in frames})==len(frames)
    benchmark=json.loads(next(Path('input/benchmark').rglob('benchmark-summary.json')).read_text())
    reference=benchmark['strict_paired_days']
    protocol=json.loads((folder/'protocol.json').read_text())
    protocol['version']='radar-cptp-fusion-v4-three-valued-20261124'
    protocol['missing_policy']='True when a valid >=threshold cell is observed; False only when all 72 frames and all ROI cells are observed and below threshold; otherwise null. AND uses three-valued logic. ALL four models and BOTH orientations share the same known-only daily set.'
    protocol['source_extraction_run']=45364706956
    protocol['selection_warning']='Common determinate set preferentially retains detected-echo days under partial coverage. Results cannot estimate full-six-day or all-month specificity or forecast skill. Unknown days are not negatives.'
    daily=[]
    for day,label in sorted(cp.items()):
        rr=[r for r in frames if r['timestamp_kst'].startswith(day)]
        try:
            value=float(label['CPTP'])
            if not math.isfinite(value) or value<0:raise ValueError()
        except (ValueError,TypeError):value=None
        actual=label['observed_lightning_09_to_15']=='True' if label.get('archive_coverage_09_to_15')=='True' and label['observed_lightning_09_to_15'] in ('True','False') else None
        m2=value>=1 if value is not None else None
        threshold=50 if value is not None and value<1 else 45 if value is not None and value<100 else 40 if value is not None else None
        row=dict(date=day,CPTP=value,threshold_dbz=threshold,actual=actual,radar_frames=len(rr),
                 reference_six_day=day in reference)
        unknown=[]
        for orientation in ORIENTATIONS:
            m1=detect(rr,orientation,45)
            m4=detect(rr,orientation,threshold) if threshold is not None else None
            row[orientation]=dict(M1=m1,M2=m2,M3=conjunction(m1,m2),M4=m4)
            unknown.extend(orientation+'_'+m for m in MODELS if row[orientation][m] is None)
        row['unknown_models']=unknown
        row['included_common']=actual is not None and not unknown
        row['exclusion_reasons']=(['lightning_unknown'] if actual is None else [])+(['CPTP_unknown'] if value is None else [])+(['radar_or_model_unknown'] if unknown else [])
        daily.append(row)
    scopes=dict(six_day_reference_common=[r for r in daily if r['included_common'] and r['reference_six_day']],
                july_determinate_common=[r for r in daily if r['included_common']])
    scores={name:{o:{m:metrics(rows,o,m) for m in MODELS} for o in ORIENTATIONS} for name,rows in scopes.items()}
    result=dict(protocol=protocol,source_frames=len(frames),reference_six_days=reference,daily=daily,scores=scores,
                reference_six_day_reproduction=benchmark['separate_scores'],
                reference_warning='Historical scores are provenance only. They did not distinguish unknown radar area; not used as missing-safe fusion estimates.')
    (out/'results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    flat=[dict(scope=s,orientation=o,model=m,**{k:v for k,v in score.items() if k!='days'})
          for s,oo in scores.items() for o,mm in oo.items() for m,score in mm.items()]
    for name,rows in [('metrics.csv',flat),('daily-decisions.csv',[
        {**{k:v for k,v in r.items() if k not in ORIENTATIONS},
         **{o+'_'+m:r[o][m] for o in ORIENTATIONS for m in MODELS}} for r in daily])]:
        with (out/name).open('x',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    manifest=[dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(Path('input').rglob('*')) if p.is_file()]
    (out/'input-manifest.json').write_text(json.dumps(manifest,indent=2))
    # Independently recompute outcome counts from final decisions and require identical sample IDs.
    for scope,oo in scores.items():
        sample_ids={tuple(v['days']) for mm in oo.values() for v in mm.values()}
        assert len(sample_ids)==1
        assert all(v['n']==sum(v[k] for k in ('TP','FP','FN','TN')) for mm in oo.values() for v in mm.values())
    assert any(r['included_common'] for r in daily),'No common determinate observations'
    print('RESULT',json.dumps(result),flush=True)


if __name__=='__main__':main()
