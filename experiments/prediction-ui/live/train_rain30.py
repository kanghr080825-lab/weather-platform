"""Measured 30-minute rain labels from two non-overlapping AWS 15m totals."""
import concurrent.futures
import io
import json
import pathlib
import sys
import joblib
import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, mean_squared_error, precision_recall_curve
from sklearn.pipeline import make_pipeline
from threadpoolctl import threadpool_limits
import collect_predict as c

HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path('horizon-output/aws-minute'); CACHE.mkdir(parents=True, exist_ok=True)


def parse(raw):
    text = raw.decode('utf-8', errors='replace')
    if '#START7777' not in text or '# YYMMDDHHMI' not in text:
        raise ValueError('Incomplete AWS minute response')
    header = next(line[1:].split() for line in text.splitlines() if line.startswith('# YYMMDDHHMI'))
    assert 'RN-15m' in header and 'STN' in header
    d = pd.read_csv(io.StringIO(text), sep=r'\s+', comment='#', names=header)
    d['time'] = pd.to_datetime(d.YYMMDDHHMI.astype(str), format='%Y%m%d%H%M')
    assert not d.duplicated(['STN', 'time']).any()
    d.attrs['response_complete'] = '#7777END' in text
    return d


def fetch_day(pair):
    station, date = pair
    path = CACHE/f'{station}-{date}.txt'
    if not path.exists():
        raw = c.fetch('AWS minute', 'https://apihub.kma.go.kr/api/typ01/cgi-bin/url/nph-aws2_min',
            {'tm1': date.replace('-', '')+'0000', 'tm2': date.replace('-', '')+'2359',
             'stn': str(station), 'disp': '0', 'help': '1'}, 4*1024**2)
        parse(raw); path.write_bytes(raw)
    return pair, parse(path.read_bytes())


def rain_label(data, origin):
    s = data.set_index('time')['RN-15m']
    # The first total covers (t,t+15m], the second (t+15m,t+30m].
    times = pd.date_range(origin+pd.Timedelta(minutes=1), periods=30, freq='min')
    coverage = s.reindex(times)
    if coverage.isna().any() or (coverage < 0).any():
        return np.nan
    return float(s.loc[origin+pd.Timedelta(minutes=15)]+s.loc[origin+pd.Timedelta(minutes=30)])


def train():
    d = pd.read_parquet(HERE/'seeds/rain_horizons_learning.parquet')
    d['time'] = pd.to_datetime(d.time)
    dates = sorted(d.time.dt.strftime('%Y-%m-%d').unique())
    train_rows = d[d.time.dt.strftime('%Y-%m-%d').isin(dates[:8])]
    # Fixed requested cities plus wet training sites; no test-label station selection.
    stations = sorted(set([108, 119, 133, 159]+train_rows.groupby('STN').mm_1h.sum().nlargest(8).index.tolist()))
    d = d[d.STN.isin(stations)].copy()
    if '--offline' in sys.argv:
        truth = pd.read_parquet(HERE/'seeds/rain30_learning_labels.parquet')
        d = d.merge(truth, on=['STN', 'time'], validate='one_to_one')
        failed = []
    else:
        d['mm_30m'] = np.nan
        pairs = [(int(stn), date) for stn in stations for date in dates]
        failed = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            pending = {pool.submit(fetch_day, pair): pair for pair in pairs}
            for n, future in enumerate(concurrent.futures.as_completed(pending), 1):
                try:
                    (stn, date), minute = future.result()
                except Exception as exc:
                    failed.append({'station': pending[future][0], 'date': pending[future][1], 'error_type': type(exc).__name__})
                    print(f'AWS day {n}/{len(pairs)} unavailable', flush=True)
                    continue
                rows = d[(d.STN == stn)&d.time.dt.strftime('%Y-%m-%d').eq(date)]
                for i, row in rows.iterrows():
                    d.loc[i, 'mm_30m'] = rain_label(minute, row.time)
                print(f'AWS day {n}/{len(pairs)}: station {stn}, {date}', flush=True)
    d = d.dropna(subset=['mm_30m'])
    extension = joblib.load(HERE/'horizon-extension.joblib')
    base = joblib.load(HERE/'rain-observations.joblib')
    features = list(dict.fromkeys(base['features']+extension['features']))
    x = d[features].to_numpy(dtype='float32'); amount = d.mm_30m.to_numpy(); y = amount >= .1
    masks = [d.time.dt.strftime('%Y-%m-%d').isin(s) for s in [dates[:8], dates[8:10], dates[10:]]]
    for mask in masks:
        assert y[mask].sum() >= 5 and (~y[mask]).sum() >= 5, 'Insufficient rain/no-rain examples'
    classifier = make_pipeline(SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True),
        HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=10, min_samples_leaf=15,
            l2_regularization=3, early_stopping=False, random_state=25))
    regressor = make_pipeline(SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True),
        HistGradientBoostingRegressor(loss='poisson', max_iter=100, max_leaf_nodes=10, min_samples_leaf=15,
            l2_regularization=3, early_stopping=False, random_state=25))
    with threadpool_limits(limits=2):
        classifier.fit(x[masks[0]], y[masks[0]]); regressor.fit(x[masks[0]], amount[masks[0]])
        vp = classifier.predict_proba(x[masks[1]])[:, 1]
        calibrator = LogisticRegression(max_iter=500).fit(logit(np.clip(vp, 1e-5, 1-1e-5)).reshape(-1, 1), y[masks[1]])
        vp = calibrator.predict_proba(logit(np.clip(vp, 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
        tp = calibrator.predict_proba(logit(np.clip(classifier.predict_proba(x[masks[2]])[:, 1], 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
        ta = np.maximum(regressor.predict(x[masks[2]]), 0)
    pr, re, th = precision_recall_curve(y[masks[1]], vp)
    f1 = 2*pr[:-1]*re[:-1]/np.maximum(pr[:-1]+re[:-1], 1e-12)
    report = {'version': 'rain30-20261125', 'stations': stations, 'label_source': 'AWS RN-15m at t+15 and t+30; complete nonnegative minute coverage',
        'split': {'train': dates[:8], 'validation': dates[8:10], 'test': dates[10:]},
        'failed_source_days': failed, 'rows': [int(m.sum()) for m in masks], 'wet_rows': [int(y[m].sum()) for m in masks],
        'test_Brier': brier_score_loss(y[masks[2]], tp),
        'climatology_Brier': brier_score_loss(y[masks[2]], np.full(masks[2].sum(), y[masks[0]].mean())),
        'test_RMSE': float(np.sqrt(mean_squared_error(amount[masks[2]], ta))),
        'mean_baseline_RMSE': float(np.sqrt(mean_squared_error(amount[masks[2]], np.full(masks[2].sum(), amount[masks[0]].mean())))),
        'operational_probability_approved': False}
    (HERE/'rain30-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    assert report['test_Brier'] < report['climatology_Brier'], 'Rain classifier failed held-out baseline check'
    assert report['test_RMSE'] < report['mean_baseline_RMSE'], 'Rain amount model failed held-out baseline check'
    extension['rain30'] = {'features': features, 'classifier': classifier, 'calibrator': calibrator,
        'regressor': regressor, 'threshold': float(th[int(np.argmax(f1))])}
    extension['version'] = 'rain30-lightning2h4h-20261125'
    joblib.dump(extension, HERE/'horizon-extension.joblib', compress=3)
    d[['STN', 'time', 'mm_30m']].to_parquet(CACHE/'measured-labels.parquet', index=False)
    print(json.dumps(report, indent=2), flush=True)

if __name__ == '__main__':
    train()
