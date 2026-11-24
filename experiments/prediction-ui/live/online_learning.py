# BEGIN: jeraldinekr-max mature-label dual-model learning and promotion gate
import copy
import datetime as dt
import io
import json
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.ensemble import HistGradientBoostingRegressor, HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, mean_squared_error
from threadpoolctl import threadpool_limits
from plan1_runtime import rain_base, rain_predict
from inference import predict_bundle


def complete_labels(previous, features, surface, events, origin):
    frames = [features] if previous is None or previous.empty else [previous, features]
    state = pd.concat(frames, ignore_index=True).drop_duplicates(['STN', 'time'], keep='first').sort_values(['time', 'STN']).reset_index(drop=True)
    state['time'] = pd.to_datetime(state.time)
    if state.time.dt.tz is not None:
        state['time'] = state.time.dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
    now = pd.Timestamp(origin).tz_localize(None)
    ready_before = now-pd.Timedelta(minutes=10)
    s = surface.set_index(['STN', 'time'])['RN']
    for h in [1, 2, 4]:
        col = f'mm_{h}h'
        if col not in state:
            state[col] = np.nan
        for i, row in state[state[col].isna() & (state.time+pd.Timedelta(hours=h) <= ready_before)].iterrows():
            keys = [(row.STN, row.time+pd.Timedelta(hours=k)) for k in range(1, h+1)]
            values = s.reindex(pd.MultiIndex.from_tuples(keys)).to_numpy()
            if np.isfinite(values).all() and (values >= 0).all():
                state.loc[i, col] = round(float(values.sum()), 3)
        state[f'wet_{h}h'] = np.where(state[col].notna(), (state[col] >= .1).astype(float), np.nan)
    e = events.copy()
    if not e.empty:
        e['time'] = pd.to_datetime(e.time, utc=True).dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
    for minutes in [30, 60]:
        for band in ['0_30km', '30_50km', 'within50km']:
            col = f'y6_{minutes}m_{band}'
            if col not in state:
                state[col] = np.nan
            pending = state[col].isna() & (state.time >= now-pd.Timedelta(hours=6)) & (state.time+pd.Timedelta(minutes=minutes) <= ready_before)
            for i, row in state[pending].iterrows():
                subset = e[(e.time > row.time)&(e.time <= row.time+pd.Timedelta(minutes=minutes))] if not e.empty else e
                if subset.empty:
                    state.loc[i, col] = 0
                    continue
                a, b = np.deg2rad(subset.latitude.to_numpy()), np.deg2rad(row.latitude)
                distance = 2*6371.0088*np.arcsin(np.sqrt(np.minimum(1, np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(subset.longitude.to_numpy()-row.longitude)/2)**2)))
                mask = distance <= 30 if band == '0_30km' else ((distance > 30)&(distance <= 50) if band == '30_50km' else distance <= 50)
                state.loc[i, col] = float(mask.any())
    return state


def fit_offset(p, y, frame, fields):
    imputer = SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)
    scale = StandardScaler()
    z = scale.fit_transform(imputer.fit_transform(frame[fields].to_numpy(dtype='float64')))
    x = np.column_stack([np.ones(len(z)), z]); offset = logit(np.clip(p, 1e-5, 1-1e-5))
    def loss(coef):
        value = offset+x@coef
        return np.mean(np.logaddexp(0, value)-y*value)+.005*np.dot(coef[1:], coef[1:]), x.T@(expit(value)-y)/len(y)+np.r_[0, .01*coef[1:]]
    result = minimize(loss, np.zeros(x.shape[1]), jac=True, method='L-BFGS-B', options={'maxiter': 400, 'ftol': 1e-10})
    if not result.success:
        raise RuntimeError('Rain correction optimizer did not converge')
    return {'imputer': imputer, 'scaler': scale, 'coefficients': result.x, 'features': fields, 'penalty': .01, 'base_logit_coefficient': 1.0}


def train_candidates(base, active_rain, active_lightning, online, rain_seed, lightning_seed, now):
    labels = [f'mm_{h}h' for h in [1, 2, 4]]+['y6_'+t for t in active_lightning['target_order']]
    if any(col not in online for col in labels):
        return {'status': 'waiting_for_labels', 'message': '미래 관측 정답을 누적 중입니다.'}, None
    known = online.dropna(subset=labels).copy()
    known['date'] = pd.to_datetime(known.time).dt.strftime('%Y-%m-%d')
    days = sorted(known.date.unique())
    if len(days) < 4:
        return {'status': 'waiting_for_validation', 'known_rows': len(known), 'message': '최소4일의 새 정답·검증 표본을 누적 중입니다.'}, None
    gate = known[known.date.isin(days[-3:])].copy()
    boundary = pd.to_datetime(gate.time).min()
    recent = known[pd.to_datetime(known.time)+pd.Timedelta(hours=4) < boundary].copy()
    if len(gate) < 200 or len(recent) < 24:
        return {'status': 'waiting_for_validation', 'known_rows': len(known), 'message': '검증200건과 학습24건의 새 성숙 표본이 필요합니다.'}, None
    for target in active_lightning['target_order']:
        counts = gate['y6_'+target].value_counts()
        if counts.get(0, 0) < 5 or counts.get(1, 0) < 5:
            return {'status': 'waiting_for_validation_classes', 'message': '낙뢰 발생·미발생 검증 사례가 부족해 모델 교체를 보류합니다.'}, None
    for h in [1, 2, 4]:
        counts = (gate[f'mm_{h}h'] >= .1).value_counts()
        if counts.get(False, 0) < 5 or counts.get(True, 0) < 5:
            return {'status': 'waiting_for_validation_classes', 'message': '강수·무강수 검증 사례가 부족해 모델 교체를 보류합니다.'}, None
    training_dates = active_rain['scope']['radar_correction_training']['train']['dates']
    old_rain = rain_seed[pd.to_datetime(rain_seed.time).dt.strftime('%Y-%m-%d').isin(training_dates)]
    old_lightning = lightning_seed[pd.to_datetime(lightning_seed.time).dt.strftime('%Y-%m-%d').isin(training_dates)]
    rain_train = pd.concat([old_rain, recent], ignore_index=True).drop_duplicates(['STN', 'time'], keep='last')
    lightning_train = pd.concat([old_lightning, recent], ignore_index=True).drop_duplicates(['STN', 'time'], keep='last')
    assert pd.to_datetime(rain_train.time).max()+pd.Timedelta(hours=4) < boundary
    assert pd.to_datetime(lightning_train.time).max()+pd.Timedelta(hours=1) < boundary
    candidate_rain, candidate_lightning = copy.deepcopy(active_rain), copy.deepcopy(active_lightning)
    radar = active_rain['radar_features']
    with threadpool_limits(limits=2):
        rp, ra = rain_base(base, rain_train)
        for j, h in enumerate([1, 2, 4]):
            y = (rain_train[f'mm_{h}h'] >= .1).to_numpy(dtype='int8')
            candidate_rain['probability_corrections'][h] = fit_offset(rp[:, j], y, rain_train, radar)
            model = make_pipeline(SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True), HistGradientBoostingRegressor(max_iter=120, max_leaf_nodes=15, min_samples_leaf=40, learning_rate=.05, l2_regularization=1, early_stopping=False, random_state=23))
            model.fit(rain_train[radar].to_numpy(dtype='float32'), rain_train[f'mm_{h}h'].to_numpy()-ra[:, j])
            candidate_rain['amount_residual_models'][h] = model
        x = lightning_train[active_lightning['features']].to_numpy(dtype='float32')
        for target in active_lightning['target_order']:
            y = lightning_train['y6_'+target].to_numpy(dtype='int8')
            imputer = lambda: SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True)
            heads = [make_pipeline(imputer(), StandardScaler(), LogisticRegression(max_iter=400, tol=1e-3)),
                make_pipeline(imputer(), RandomForestClassifier(n_estimators=80, max_depth=14, min_samples_leaf=20, n_jobs=2, random_state=23)),
                make_pipeline(imputer(), HistGradientBoostingClassifier(max_iter=120, max_leaf_nodes=15, max_bins=63, min_samples_leaf=40, learning_rate=.08, l2_regularization=1, early_stopping=False, random_state=23))]
            for head in heads:
                head.fit(x, y)
            candidate_lightning['heads'][target] = heads
        ap, aa = rain_predict(base, active_rain, gate); cp, ca = rain_predict(base, candidate_rain, gate)
        al = predict_bundle(active_lightning, gate); cl = predict_bundle(candidate_lightning, gate)
    checks = []
    for j, h in enumerate([1, 2, 4]):
        y = gate[f'mm_{h}h'].to_numpy(); wet = y >= .1
        checks.append({'model': 'rain', 'target': str(h)+'h', 'active_Brier': brier_score_loss(wet, ap[:, j]), 'candidate_Brier': brier_score_loss(wet, cp[:, j]),
                       'active_RMSE': np.sqrt(mean_squared_error(y, aa[:, j])), 'candidate_RMSE': np.sqrt(mean_squared_error(y, ca[:, j]))})
    for j, target in enumerate(active_lightning['target_order']):
        y = gate['y6_'+target].to_numpy()
        checks.append({'model': 'lightning', 'target': target, 'active_Brier': brier_score_loss(y, al[:, j]), 'candidate_Brier': brier_score_loss(y, cl[:, j])})
    passed = all(c['candidate_Brier'] <= c['active_Brier']+1e-6 and c.get('candidate_RMSE', 0) <= c.get('active_RMSE', 0)+1e-6 for c in checks)
    improved = any(c['candidate_Brier'] < c['active_Brier']-1e-6 for c in checks)
    report = {'status': 'candidate_accepted' if passed and improved else 'candidate_rejected', 'checks': checks,
              'new_training_rows': len(recent), 'gate_rows': len(gate), 'gate_start_kst': boundary.isoformat(),
              'training_end_plus4h_before_gate': True, 'rain_observation_base_retrained': False,
              'rain_correction_retrained': True, 'lightning_heads_retrained': True,
              'calibration_policy': 'Original lightning calibrators and decision thresholds frozen; gate is not used for fitting.', 'operational_probability_approved': False}
    return report, (candidate_rain, candidate_lightning)
# END: jeraldinekr-max mature-label dual-model learning and promotion gate
