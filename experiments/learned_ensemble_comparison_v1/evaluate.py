"""Paired test of the actual frozen learned ensemble with and without CPTP."""
import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import time
import urllib.parse
import urllib.request

os.environ.setdefault('OMP_NUM_THREADS','2')
os.environ.setdefault('OPENBLAS_NUM_THREADS','2')
import joblib
import numpy as np
import pandas as pd
from scipy.special import expit,logit
from sklearn.metrics import average_precision_score
from threadpoolctl import threadpool_limits
from frozen_inference import predict_bundle

HERE=Path(__file__).parent
OUT=Path('learned-cptp-output')
KST=dt.timezone(dt.timedelta(hours=9))


def adjust(probability,cptp):
    factor=.5 if cptp<1 else 1 if cptp<100 else 2
    return expit(logit(np.clip(probability,1e-12,1-1e-12))+math.log(factor))


def request(endpoint,params):
    key=os.environ['KMA_API_KEY'].strip()
    if not key:raise ValueError('Missing KMA key')
    url=endpoint+'?'+urllib.parse.urlencode({**params,'authKey':key})
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'weather-platform-learned-cptp-paired-v1'})
            with urllib.request.urlopen(req,timeout=65) as response:raw=response.read(16*1024**2+1)
            if len(raw)>16*1024**2 or key.encode() in raw:raise ValueError('Unsafe response')
            return raw
        except Exception:
            if attempt==2:raise RuntimeError('Provider request failed') from None
            time.sleep(2*(attempt+1))


def parse_lightning(raw,start,stop):
    text=raw.decode('utf-8-sig',errors='strict').strip()
    if not text.startswith('#START7777') or not text.endswith('#7777END'):raise ValueError('Incomplete lightning response')
    events={}
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):continue
        x=line.split()
        if len(x)<7 or not x[0].isdigit():raise ValueError('Lightning schema')
        stamp=dt.datetime.fromisoformat(x[1]+'T'+x[2])
        if stamp.tzinfo is None:raise ValueError('Lightning timezone')
        stamp=stamp.astimezone(KST)
        lon,lat=float(x[5]),float(x[6])
        if not start<=stamp<stop or not(-180<=lon<=180 and -90<=lat<=90):raise ValueError('Lightning range')
        a,b=map(math.radians,(37.0906,lat))
        dy,dx=math.radians(lat-37.0906),math.radians(lon-127.0297)
        distance=12742.0176*math.asin(min(1,math.sqrt(math.sin(dy/2)**2+math.cos(a)*math.cos(b)*math.sin(dx/2)**2)))
        if distance<=50:events[x[0]]=(stamp,distance)
    return events


def echo_features(values):
    numeric=values>-20000
    n=int(numeric.sum())
    row=dict(max_dbz=float(values[numeric].max()/100) if n else np.nan,
             numeric_fraction=n/len(values),null_fraction=float(np.mean(values==-25000)),
             outside_fraction=float(np.mean(values==-30000)),floor_fraction=float(np.mean(values==-20000)),
             other_below_floor_fraction=float(np.mean((values<-20000)&(values!=-25000)&(values!=-30000))))
    for level in (35,45):
        count=int(np.count_nonzero(values>=level*100))
        row[f'fraction_ge{level}']=count/n if n else np.nan
        row[f'nominal_km2_ge{level}']=count*.25 if n else np.nan
    return row


def score(y,pred,probability=None):
    counts=dict(TP=int(np.sum(y&pred)),FP=int(np.sum(~y&pred)),FN=int(np.sum(y&~pred)),TN=int(np.sum(~y&~pred)))
    tp,fp,fn=counts['TP'],counts['FP'],counts['FN']
    ratio=lambda a,b:a/b if b else None
    result=dict(n=len(y),positive=int(y.sum()),**counts,POD=ratio(tp,tp+fn),FAR=ratio(fp,tp+fp),CSI=ratio(tp,tp+fp+fn))
    if probability is not None:
        result['Brier']=float(np.mean((probability-y.astype(float))**2))
        result['AP']=float(average_precision_score(y,probability)) if y.any() else None
    return result


def main():
    OUT.mkdir(exist_ok=False)
    (OUT/'raw').mkdir()
    snapshot=json.loads((HERE/'snapshot.json').read_text())
    protocol=json.loads((HERE/'protocol.json').read_text())
    assert hashlib.sha256((HERE/'frozen-model.joblib').read_bytes()).hexdigest()==snapshot['model_sha256']
    bundle=joblib.load(HERE/'frozen-model.joblib')
    fixture=np.load(HERE/'model-parity-fixture.npz')
    with threadpool_limits(limits=2):
        parity=predict_bundle(bundle,pd.DataFrame(fixture['x'],columns=bundle['features']))
    assert np.allclose(parity,fixture['expected'],rtol=1e-7,atol=1e-7)
    (OUT/'model-parity.json').write_text(json.dumps(dict(model_sha256=snapshot['model_sha256'],
        max_abs_error=float(np.max(np.abs(parity-fixture['expected']))),passed=True),indent=2))
    labels=list(csv.DictReader(Path('input/v3/monthly-cptp-labels.csv').open()))
    prohibited={d.replace('-','') for d in snapshot['train_dates']+snapshot['validation_dates']}
    dates=[];excluded=[]
    for row in labels:
        day=row['date']
        if day in prohibited:
            excluded.append(dict(date=day,reason='original_model_training_or_calibration_date'));continue
        try:
            cp=float(row['CPTP'])
            if not math.isfinite(cp):raise ValueError()
        except (ValueError,TypeError):
            excluded.append(dict(date=day,reason='CPTP_unavailable'));continue
        dates.append((day,cp))
    assert len(dates)==15
    rings=np.load(HERE/'osan-hsr-rings.npz')
    radar_specs={}
    for day,cp in dates:
        for hour in protocol['origins_kst']:
            origin=dt.datetime.strptime(day,'%Y%m%d').replace(hour=hour,tzinfo=KST)
            for lag in (10,20,40,70):
                observed=origin-dt.timedelta(minutes=lag)
                radar_specs[observed.strftime('%Y%m%d%H%M')]=observed
    def radar_item(item):
        stamp,observed=item
        try:
            payload=request('https://apihub.kma.go.kr/api/typ04/url/rdr_cmp_file.php',dict(tm=stamp,data='bin',cmp='hsr'))
            raw=gzip.decompress(payload)
            if len(raw)!=1024+2305*2881*2 or raw[0]!=1 or struct.unpack_from('<h',raw,1)[0]!=5 or struct.unpack_from('<4h',raw,20)!=(2305,2881,1,500) or raw[18]!=1 or raw[33]!=1:raise ValueError('HSR header')
            actual=dt.datetime(*struct.unpack_from('<h5B',raw,3),tzinfo=KST)
            created=dt.datetime(*struct.unpack_from('<h5B',raw,10),tzinfo=KST)
            if actual!=observed:raise ValueError('HSR timestamp')
            values=np.frombuffer(raw,dtype='<i2',offset=1024)
            features={radius:echo_features(values[rings[str(radius)]]) for radius in (10,30,50)}
            (OUT/'raw'/(stamp+'.hsr.bin.gz')).write_bytes(payload)
            return stamp,dict(created=created,features=features,sha256=hashlib.sha256(payload).hexdigest(),error=None)
        except Exception as error:return stamp,dict(error=type(error).__name__)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:radar=dict(pool.map(radar_item,sorted(radar_specs.items())))
    print('HSR',sum(not r['error'] for r in radar.values()),'/',len(radar),flush=True)
    ledger={stamp:{**{k:v for k,v in r.items() if k!='features'},'created':r.get('created').isoformat() if r.get('created') else None} for stamp,r in radar.items()}
    (OUT/'radar-ledger.json').write_text(json.dumps(ledger,indent=2))
    def lightning_item(spec):
        day,hour=spec
        start=dt.datetime.strptime(day,'%Y%m%d').replace(hour=hour,tzinfo=KST);stop=start+dt.timedelta(hours=1)
        stamp=start.strftime('%Y%m%d%H%M')
        try:
            preserved=Path('input/v3/lightning-raw')/(stamp+'.txt.gz')
            raw=gzip.decompress(preserved.read_bytes()) if preserved.exists() else request(
                'https://apihub.kma.go.kr/api/typ01/url/lgt_kma_nx1.php',dict(tm1=stamp,tm2=(stop-dt.timedelta(minutes=1)).strftime('%Y%m%d%H%M')))
            events=parse_lightning(raw,start,stop)
            with gzip.open(OUT/'raw'/(stamp+'.lightning.txt.gz'),'xb') as f:f.write(raw)
            return (day,hour),dict(events=events,sha256=hashlib.sha256(raw).hexdigest(),error=None)
        except Exception as error:return (day,hour),dict(error=type(error).__name__)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        lightning=dict(pool.map(lightning_item,[(day,hour) for day,cp in dates for hour in range(6,16)]))
    (OUT/'lightning-ledger.json').write_text(json.dumps({day+str(hour):{k:v for k,v in r.items() if k!='events'} for (day,hour),r in lightning.items()},indent=2))
    print('LIGHTNING',sum(not r['error'] for r in lightning.values()),'/',len(lightning),flush=True)
    rows=[]
    for day,cp in dates:
        for hour in protocol['origins_kst']:
            origin=dt.datetime.strptime(day,'%Y%m%d').replace(hour=hour,tzinfo=KST)
            rr=[radar[(origin-dt.timedelta(minutes=lag)).strftime('%Y%m%d%H%M')] for lag in (10,20,40,70)]
            needed=[lightning[(day,h)] for h in range(hour-6,hour+2)]
            if any(r['error'] for r in rr) or any(r['error'] for r in needed):
                excluded.append(dict(origin=origin.isoformat(),reason='missing_radar_or_lightning_window'));continue
            if any(r['created']>origin for r in rr):
                excluded.append(dict(origin=origin.isoformat(),reason='radar_created_after_origin'));continue
            events={}
            for r in needed:events.update(r['events'])
            row=dict(date=day,time=origin.isoformat(),CPTP=cp)
            for lag,r in zip((0,10,30,60),rr):
                for radius,values in r['features'].items():
                    row.update({f'echo{radius}_{k}_lag{lag}':v for k,v in values.items()})
            for radius in (10,30,50):
                for variable in ('max_dbz','fraction_ge35','fraction_ge45','nominal_km2_ge35'):
                    key=f'echo{radius}_{variable}'
                    for lag in (10,30,60):row[key+f'_change{lag}']=row[key+'_lag0']-row[key+f'_lag{lag}']
                for lag in range(6):
                    n=sum(distance<=radius and lag<=(origin-when).total_seconds()/3600<lag+1 for when,distance in events.values())
                    row[f'lgt{radius}_lag{lag}']=float(np.log1p(n))
            for horizon in (30,60):
                row[f'actual_{horizon}m']=any(origin<when<=origin+dt.timedelta(minutes=horizon) for when,distance in events.values())
            rows.append(row)
    assert rows,'No comparable predictions'
    frame=pd.DataFrame(rows)
    assert not set(bundle['features'])-set(frame.columns)
    frame.to_parquet(OUT/'features-and-labels.parquet',index=False)
    with threadpool_limits(limits=2):probabilities=predict_bundle(bundle,frame)
    decisions=[];results={}
    reference={'20250701','20250702','20250704','20250705','20250706','20250707'}
    for horizon in (30,60):
        j=bundle['target_order'].index(f'{horizon}m_within50km')
        probability=probabilities[:,j];threshold=bundle['thresholds'][j]
        original=probability>=threshold
        veto=original&(frame.CPTP.to_numpy()>=1)
        adjusted=np.array([adjust(p,c) for p,c in zip(probability,frame.CPTP)])
        changed=adjusted>=threshold
        for i,r in enumerate(rows):
            decisions.append(dict(date=r['date'],origin=r['time'],horizon_minutes=horizon,CPTP=r['CPTP'],actual=r[f'actual_{horizon}m'],
                original_probability=float(probability[i]),adjusted_probability=float(adjusted[i]),frozen_threshold=threshold,
                original_alert=bool(original[i]),CPTP_verified_alert=bool(veto[i]),CPTP_adjusted_alert=bool(changed[i])))
        results[str(horizon)]={}
        for scope,mask in [('reference_six_days_unseen_subset',frame.date.isin(reference).to_numpy()),('july_unseen_common',np.ones(len(frame),dtype=bool))]:
            y=frame[f'actual_{horizon}m'].to_numpy(dtype=bool)[mask]
            result=dict(days=sorted(frame.loc[mask,'date'].unique().tolist()),n_origins=int(mask.sum()),
                ExistingEnsemble=score(y,original[mask],probability[mask]),
                ExistingEnsemble_CPTPVerification=score(y,veto[mask]),
                ExistingEnsemble_CPTPAdjustment=score(y,changed[mask],adjusted[mask]))
            for name,pred in [('CPTPVerification',veto),('CPTPAdjustment',changed)]:
                before=original[mask];after=pred[mask]
                result[name+'_paired_changes']=dict(false_alarms_removed=int(np.sum(~y&before&~after)),
                    false_alarms_added=int(np.sum(~y&~before&after)),hits_lost=int(np.sum(y&before&~after)),hits_added=int(np.sum(y&~before&after)))
            results[str(horizon)][scope]=result
    with (OUT/'paired-decisions.csv').open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(decisions[0]));w.writeheader();w.writerows(decisions)
    summary=dict(protocol=protocol,snapshot=snapshot,results=results,excluded=excluded,
                 actual_origins=len(rows),requested_origins=len(dates)*3,HSR_frames=len(radar),
                 source_run=45364706956,model_refitted=False,thresholds_refitted=False)
    (OUT/'results.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print('RESULT',json.dumps(summary),flush=True)


if __name__=='__main__':main()
