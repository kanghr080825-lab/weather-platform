# BEGIN: jeraldinekr-max verified additional20 feature extraction
import datetime as dt,gzip,hashlib,json,pathlib,struct
import numpy as np
import pandas as pd
HERE=pathlib.Path(__file__).parent
OUT=pathlib.Path('additional20-output')


def extract():
    OUT.mkdir(exist_ok=False)
    base=pd.read_parquet(HERE/'additional-base-labels.parquet')
    pairs=pd.read_json(HERE/'coordinate-pairs.json')
    rings=np.load(HERE/'national-rings.npz')
    ledger={}
    for path in pathlib.Path('input/radar20').rglob('manifest.jsonl'):
        for line in path.read_text().splitlines():
            r=json.loads(line)
            if r['status']!='downloaded':continue
            stamp=r['time_kst']
            if stamp in ledger:assert ledger[stamp]['sha256']==r['sha256']
            ledger[stamp]=r
    files={}
    for path in pathlib.Path('input/radar20').rglob('*.bin.gz'):
        stamp=path.name[:12]
        assert stamp not in files,'Duplicate source file'
        files[stamp]=path
    wanted=sorted({(origin-pd.Timedelta(minutes=minutes)).strftime('%Y%m%d%H%M')
                   for origin in base.time.unique() for minutes in (10,20,40,70)})
    missing=[s for s in wanted if s not in ledger or s not in files]
    audit=dict(download_run=45301734972,source_frames=len(files),manifest_frames=len(ledger),required_frames=len(wanted),missing_required=missing)
    (OUT/'source-coverage.json').write_text(json.dumps(audit,indent=2))
    assert not missing,'Required radar is missing; never impute file absence'
    data=[];source_audit=[]
    for i,stamp in enumerate(wanted):
        payload=files[stamp].read_bytes()
        assert hashlib.sha256(payload).hexdigest()==ledger[stamp]['sha256']
        raw=gzip.decompress(payload)
        assert len(raw)==1024+2305*2881*2
        assert raw[0]==1 and struct.unpack_from('<h',raw,1)[0]==5
        assert struct.unpack_from('<4h',raw,20)==(2305,2881,1,500) and raw[18]==1 and raw[33]==1
        observed=dt.datetime(*struct.unpack_from('<h5B',raw,3));created=dt.datetime(*struct.unpack_from('<h5B',raw,10))
        assert observed.strftime('%Y%m%d%H%M')==stamp
        if ledger[stamp].get('raw_sha256'):assert hashlib.sha256(raw).hexdigest()==ledger[stamp]['raw_sha256']
        values=np.frombuffer(raw,dtype='<i2',offset=1024)
        record=dict(geoid=pairs.geoid.to_numpy(),radar_time=observed,radar_created=created)
        for radius in (10,30,50):
            indices=rings[f'indices{radius}'];mask=rings[f'mask{radius}'];size=mask.sum(axis=1)
            v=values[indices];numeric=mask&(v>-20000);n=numeric.sum(axis=1)
            maximum=np.max(np.where(numeric,v,-32768),axis=1).astype('float32')/100;maximum[n==0]=np.nan
            cols=dict(max_dbz=maximum,numeric_fraction=n/size,
                null_fraction=((v==-25000)&mask).sum(axis=1)/size,
                outside_fraction=((v==-30000)&mask).sum(axis=1)/size,
                floor_fraction=((v==-20000)&mask).sum(axis=1)/size,
                other_below_floor_fraction=((v<-20000)&(v!=-25000)&(v!=-30000)&mask).sum(axis=1)/size)
            for threshold in (35,45):
                strong=((v>=threshold*100)&mask).sum(axis=1)
                cols[f'fraction_ge{threshold}']=np.divide(strong,n,out=np.full(len(n),np.nan),where=n>0)
                area=strong.astype('float64')*.25;area[n==0]=np.nan
                cols[f'nominal_km2_ge{threshold}']=area
            record.update({f'echo{radius}_{k}':v for k,v in cols.items()})
        data.append(pd.DataFrame(record))
        source_audit.append(dict(timestamp_kst=stamp,created_kst=created.isoformat(),gzip_sha256=ledger[stamp]['sha256']))
        if i==len(wanted)-1 or wanted[i+1][:8]!=stamp[:8]:print('EXTRACTED',stamp[:8],i+1,'/',len(wanted),flush=True)
    f=pd.concat(data,ignore_index=True)
    f.to_parquet(OUT/'additional-radar-features.parquet',index=False)
    pd.DataFrame(source_audit).to_csv(OUT/'source-frame-audit.csv',index=False)
    original=len(base);d=base.copy();radar_cols=[c for c in f if c.startswith('echo')]
    for minutes,lag in ((10,0),(20,10),(40,30),(70,60)):
        part=f[['geoid','radar_time','radar_created']+radar_cols].copy()
        part['time']=part.radar_time+pd.Timedelta(minutes=minutes)
        part=part[part.radar_created<=part.time].drop(columns=['radar_time','radar_created'])
        part=part.rename(columns={c:f'{c}_lag{lag}' for c in radar_cols})
        d=d.merge(part,on=['time','geoid'],how='inner',validate='one_to_one')
    for radius in (10,30,50):
        for variable in ('max_dbz','fraction_ge35','fraction_ge45','nominal_km2_ge35'):
            c=f'echo{radius}_{variable}'
            for lag in (10,30,60):d[c+f'_change{lag}']=d[c+'_lag0']-d[c+f'_lag{lag}']
    d=d.sort_values(['time','STN']).reset_index(drop=True)
    assert set(d.date)==set(base.date),'Entire selected day lost'
    assert not d.duplicated(['time','STN']).any()
    d.to_parquet(OUT/'additional-learning.parquet',index=False)
    coverage=pd.DataFrame(dict(before=base.groupby('date').size(),after=d.groupby('date').size())).fillna(0).astype(int)
    coverage.to_csv(OUT/'row-coverage.csv')
    (OUT/'feature-summary.json').write_text(json.dumps(dict(**audit,original_eligible_rows=original,matched_rows=len(d),
       excluded_due_to_source_creation=original-len(d),dates=sorted(d.date.unique()),stations=int(d.STN.nunique())),indent=2))
    print('FEATURES_COMPLETE',len(d), '/',original,flush=True)
    return d
# END: jeraldinekr-max verified additional20 feature extraction
