"""Train 2h/4h heads from complete, contiguous measured hourly lightning labels."""
import json
import pathlib
import joblib
import numpy as np
import pandas as pd
from scipy.special import logit
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, precision_recall_curve, confusion_matrix
from sklearn.pipeline import make_pipeline
from threadpoolctl import threadpool_limits

HERE = pathlib.Path(__file__).resolve().parent
BANDS = ['0_30km', '30_50km', 'within50km']


def labels(data, hours, band):
    indexed = data.set_index(['STN', 'time'])
    # Each existing label covers (t,t+1h]. Require every exact future origin,
    # never fill missing coverage with non-occurrence.
    parts = []
    for k in range(hours):
        keys = pd.MultiIndex.from_arrays([data.STN, data.time+pd.Timedelta(hours=k)])
        parts.append(indexed[f'y6_60m_{band}'].reindex(keys).to_numpy())
    values = np.column_stack(parts)
    return np.where(np.isfinite(values).all(axis=1), np.nanmax(values, axis=1), np.nan)


def train():
    d = pd.read_parquet(HERE/'seeds/lightning_ranges6_learning.parquet')
    d['time'] = pd.to_datetime(d.time)
    assert not d.duplicated(['STN', 'time']).any()
    dates = sorted(d.time.dt.strftime('%Y-%m-%d').unique())
    features = joblib.load(HERE/'model.joblib')['features']
    report = {'version': 'lightning-2h4h-20261125', 'label_source': 'union of exact contiguous validated 1h event labels',
        'split': {'train': dates[:8], 'validation': dates[8:10], 'test': dates[10:]},
        'operational_probability_approved': False, 'metrics': []}
    bundle = {'version': report['version'], 'features': features, 'heads': {}}
    for h in [2, 4]:
        for band in BANDS:
            y = labels(d, h, band)
            valid = np.isfinite(y)
            date = d.time.dt.strftime('%Y-%m-%d')
            masks = [valid & date.isin(s) for s in [dates[:8], dates[8:10], dates[10:]]]
            # Labels must end inside each split; date gaps are larger than 4h.
            for mask in masks:
                assert len(np.unique(y[mask])) == 2
            x = d[features].to_numpy(dtype='float32')
            model = make_pipeline(SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True),
                HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=15, min_samples_leaf=35,
                    learning_rate=.07, l2_regularization=2, early_stopping=False, random_state=25))
            with threadpool_limits(limits=2):
                model.fit(x[masks[0]], y[masks[0]])
                vp = model.predict_proba(x[masks[1]])[:, 1]
                cal = LogisticRegression(C=1., max_iter=500)
                cal.fit(logit(np.clip(vp, 1e-5, 1-1e-5)).reshape(-1, 1), y[masks[1]])
                vp = cal.predict_proba(logit(np.clip(vp, 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
                tp = cal.predict_proba(logit(np.clip(model.predict_proba(x[masks[2]])[:, 1], 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
            precision, recall, thresholds = precision_recall_curve(y[masks[1]], vp)
            f1 = 2*precision[:-1]*recall[:-1]/np.maximum(precision[:-1]+recall[:-1], 1e-12)
            threshold = float(thresholds[int(np.argmax(f1))])
            target = f'{h*60}m_{band}'
            bundle['heads'][target] = {'model': model, 'calibrator': cal, 'threshold': threshold}
            truth = y[masks[2]]
            tn, fp, fn, yes = confusion_matrix(truth, tp >= threshold, labels=[0, 1]).ravel()
            row = {'target': target, 'train_rows': int(masks[0].sum()), 'validation_rows': int(masks[1].sum()),
                'test_rows': int(masks[2].sum()), 'test_positive': int(truth.sum()), 'threshold': threshold,
                'test_Brier': brier_score_loss(truth, tp),
                'climatology_Brier': brier_score_loss(truth, np.full(len(truth), y[masks[0]].mean())),
                'POD': float(yes/max(1, yes+fn)), 'FAR': float(fp/max(1, yes+fp)), 'CSI': float(yes/max(1, yes+fp+fn))}
            report['metrics'].append(row); print(json.dumps(row), flush=True)
    assert all(m['test_Brier'] < m['climatology_Brier'] for m in report['metrics']), 'A new head did not beat training climatology on held-out dates'
    joblib.dump(bundle, HERE/'horizon-extension.joblib', compress=3)
    (HERE/'horizon-extension-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('All six new heads passed held-out Brier checks; existing models unchanged.')

if __name__ == '__main__':
    train()
