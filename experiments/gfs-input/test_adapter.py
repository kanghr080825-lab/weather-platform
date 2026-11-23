import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from adapter import align, targets, utc, decode_grib
from experiment import compare, save_versioned

T=pd.Timestamp('2026-01-01T06:00Z')


def anchors(time=T):
    return pd.DataFrame([dict(site_id='133',latitude=36.37,longitude=127.37,time=time)])


def gfs(available=T, value=5.):
    return pd.DataFrame([dict(site_id='133',feature='gfs_CAPE_surface',value=value,
        cycle=T-pd.Timedelta(hours=6),available_at=available,valid_time=T)])


def obs(source='radar', observed=T, available=T, lon=127.37):
    return pd.DataFrame([dict(source=source,feature='value',value=9.,latitude=36.37,
        longitude=lon,observed_at=observed,available_at=available)])


def test_timezone():
    with pytest.raises(ValueError): utc('2026-01-01')
    assert utc('2026-01-01T15:00+09:00')==T


def test_gfs_availability():
    assert np.isnan(align(anchors(),gfs(T+pd.Timedelta(seconds=1)),pd.DataFrame()).gfs_CAPE_surface[0])
    assert align(anchors(),gfs(),pd.DataFrame()).gfs_CAPE_surface[0]==5


def test_latest_available_cycle():
    old=gfs(value=2); new=gfs(T+pd.Timedelta(seconds=1),99)
    new['cycle']=T-pd.Timedelta(hours=1)
    assert align(anchors(),pd.concat([old,new]),pd.DataFrame()).gfs_CAPE_surface[0]==2


@pytest.mark.parametrize('source',['asos','radar','satellite'])
@pytest.mark.parametrize('change',['future','delayed','distant','stale'])
def test_observation_filters(source,change):
    o=obs(source)
    if change=='future': o['observed_at']=T+pd.Timedelta(seconds=1)
    if change=='delayed': o['available_at']=T+pd.Timedelta(seconds=1)
    if change=='distant': o['longitude']=130.
    if change=='stale': o['observed_at']=T-pd.Timedelta(hours=2)
    row=align(anchors(),pd.DataFrame(),o).iloc[0]
    assert np.isnan(row[source+'_value']) and row[source+'_value_missing']==1


def test_alignment_and_missing():
    observations=pd.concat([obs(s) for s in ['asos','radar','satellite']])
    row=align(anchors(),gfs(),observations).iloc[0]
    assert all(row[s+'_value']==9 for s in ['asos','radar','satellite'])
    assert row.gfs_CAPE_surface_missing==0 and row.gfs_TMP_2m_missing==1


def test_domain_and_stale_valid():
    a=anchors(); a['longitude']=150
    assert np.isnan(align(a,gfs(),pd.DataFrame()).gfs_CAPE_surface[0])
    g=gfs(); g['valid_time']=T-pd.Timedelta(hours=4)
    assert np.isnan(align(anchors(),g,pd.DataFrame()).gfs_CAPE_surface[0])


def intervals(kind='rain',known=True):
    return pd.DataFrame([dict(site_id='133',kind=kind,start=T+pd.Timedelta(minutes=i),end=T+pd.Timedelta(minutes=i+10),value=int(i==40),known=known) for i in range(0,60,10)])


def test_four_separate_targets():
    r=targets(anchors(),pd.concat([intervals(),intervals('lightning')])).iloc[0]
    assert r.y_rain_30==r.y_lightning_30==0
    assert r.y_rain_60==r.y_lightning_60==1


@pytest.mark.parametrize('failure',['gap','unknown','overlap','negative'])
def test_unknown_labels(failure):
    x=intervals()
    if failure=='gap': x=x.drop(0)
    if failure=='unknown': x.loc[0,'known']=False
    if failure=='overlap': x=pd.concat([x,x.iloc[:1]])
    if failure=='negative': x.loc[0,'value']=-999
    assert np.isnan(targets(anchors(),x).y_rain_60[0])


def test_hourly_not_half_hour():
    x=intervals().iloc[:1].copy(); x['end']=T+pd.Timedelta(hours=1)
    r=targets(anchors(),x).iloc[0]
    assert np.isnan(r.y_rain_30) and r.y_rain_60==0


def cohort():
    rng=np.random.default_rng(23); n=360
    d=pd.DataFrame(dict(site_id='133',time=pd.date_range(T,periods=n,freq='h'),asos_tmp=rng.normal(size=n),gfs_CAPE_surface=rng.normal(size=n)))
    for kind in ['rain','lightning']:
        for h in [30,60]: d[f'y_{kind}_{h}']=(np.arange(n)%3==0).astype(int)
    return d


def test_paired_ablation():
    d=cohort(); r=compare(d,['asos_tmp'],d.time[119],d.time[239])
    for task in r['tasks'].values():
        assert task['status']=='complete'
        assert task['without_gfs']['test']['n']==task['with_gfs']['test']['n']
        assert task['counts']==[119,119,120]  # boundary labels purged


def test_no_gfs_no_claim():
    d=cohort(); d['gfs_CAPE_surface']=np.nan
    assert all(v['status']=='blocked' for v in compare(d,['asos_tmp'],d.time[119],d.time[239])['tasks'].values())


@pytest.mark.parametrize('column',['y_rain_60','gfs_CAPE_surface','time'])
def test_feature_leak_rejected(column):
    d=cohort()
    with pytest.raises(ValueError): compare(d,[column],d.time[119],d.time[239])


def test_backup_max_five(tmp_path):
    path=tmp_path/'report.json'
    for i in range(9): save_versioned(path,str(i))
    assert path.read_text()=='8'
    assert len(list((tmp_path/'backups').iterdir()))==5
    assert sorted(int(p.read_text()) for p in (tmp_path/'backups').iterdir())==list(range(3,8))


def test_real_grib_if_present():
    path=Path(__file__).parent/'data/gfs_2026112300_f006_korea.grib2'
    if not path.exists(): pytest.skip('Original workflow artifact not present')
    d,inventory=decode_grib(path,anchors())
    assert len(d)==14 and len(inventory)==16
    assert set(x.split('_')[1] for x in d.feature)=={'CAPE','RH','TMP','UGRD','VGRD','APCP'}
    assert d.feature.is_unique
    r=d[d.feature=='gfs_APCP_surface'].iloc[0]
    assert r.interval_end-r.interval_start==pd.Timedelta(hours=6)
    # Actual download was after valid time + 3h: no retrospective leakage.
    a=anchors(r.available_at)
    assert align(a,d,pd.DataFrame()).gfs_CAPE_surface.isna().all()
