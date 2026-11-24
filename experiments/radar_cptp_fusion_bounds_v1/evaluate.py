"""Exact marginal identification bounds: unknown predictions stay unknown."""
import csv
import json
from pathlib import Path


def bounds(rows,orientation,model):
    counts=dict(TP=0,FP=0,FN=0,TN=0)
    up=un=0
    for r in rows:
        actual,pred=r['actual'],r[orientation][model]
        assert type(actual) is bool
        if pred is None:
            if actual:up+=1
            else:un+=1
        else:
            counts['TP' if actual and pred else 'FP' if pred else 'FN' if actual else 'TN']+=1
    possibilities=[]
    for extra_tp in range(up+1):
        for extra_fp in range(un+1):
            tp,fp,fn,tn=counts['TP']+extra_tp,counts['FP']+extra_fp,counts['FN']+up-extra_tp,counts['TN']+un-extra_fp
            ratio=lambda a,b:a/b if b else None
            possibilities.append(dict(TP=tp,FP=fp,FN=fn,TN=tn,POD=ratio(tp,tp+fn),FAR=ratio(fp,tp+fp),CSI=ratio(tp,tp+fp+fn)))
    limits={k:[min(x[k] for x in possibilities if x[k] is not None),max(x[k] for x in possibilities if x[k] is not None)]
            if any(x[k] is not None for x in possibilities) else [None,None] for k in possibilities[0]}
    return dict(n=len(rows),days=[r['date'] for r in rows],known_counts=counts,
                unknown_positive_days=up,unknown_negative_days=un,bounds=limits)


def main():
    source=json.loads(next(Path('input').rglob('results.json')).read_text())
    scopes=dict(original_six_days=[r for r in source['daily'] if r['reference_six_day']],
                july_20_cptp_and_lightning_days=[r for r in source['daily'] if r['CPTP'] is not None and r['actual'] is not None])
    assert len(scopes['original_six_days'])==6
    assert len(scopes['july_20_cptp_and_lightning_days'])==20
    scores={s:{o:{m:bounds(rows,o,m) for m in ('M1','M2','M3','M4')} for o in ('north_up','south_up')} for s,rows in scopes.items()}
    out=Path('fusion-bounds-output');out.mkdir(exist_ok=False)
    result=dict(source_run=45366826864,method='Exact marginal ranges over all possible positive/negative completions of UNKNOWN predictions. No imputation and no missing-as-negative. Bounds are identification ranges, not confidence intervals. Each model and both orientations use the same six or twenty dates.',
                fixed_protocol=source['protocol'],scores=scores,determinate_common_scores=source['scores'])
    (out/'bounds.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    flat=[]
    for s,oo in scores.items():
        for o,mm in oo.items():
            for m,v in mm.items():
                row=dict(scope=s,orientation=o,model=m,n=v['n'],unknown_positive_days=v['unknown_positive_days'],unknown_negative_days=v['unknown_negative_days'])
                for key,(low,high) in v['bounds'].items():row[key+'_lower']=low;row[key+'_upper']=high
                flat.append(row)
    with (out/'bounds.csv').open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(flat[0]));w.writeheader();w.writerows(flat)
    print('RESULT',json.dumps(result),flush=True)


if __name__=='__main__':main()
