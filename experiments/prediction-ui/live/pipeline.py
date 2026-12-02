# BEGIN: jeraldinekr-max hourly and manual two-model collection learning pipeline
import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import tempfile
import uuid
import zipfile
import joblib
import pandas as pd
import numpy as np
from threadpoolctl import threadpool_limits
import collect_predict as collector
from github_store import GitHubStore
from online_learning import complete_labels, train_candidates
from plan1_runtime import load_models, rain_predict
from inference import predict_bundle

HERE = pathlib.Path(__file__).resolve().parent


def unpack_models(raw, directory, required=True):
    names = ['rain-observations.joblib', 'rain-radar-correction.joblib', 'model.joblib']
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for name in names:
            if name == 'rain-observations.joblib' and name not in archive.namelist():
                (directory/name).write_bytes((HERE/name).read_bytes())
                continue
            info = archive.getinfo(name)
            if info.file_size > 64*1024**2:
                raise ValueError('Model size cap exceeded')
            (directory/name).write_bytes(archive.read(name))
    return load_models(directory)


def model_archive(base, rain, lightning):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as archive:
        for name, model in [('rain-radar-correction.joblib', rain), ('model.joblib', lightning)]:
            content = io.BytesIO(); joblib.dump(model, content, compress=3); archive.writestr(name, content.getvalue())
    return output.getvalue()


def apply_forecasts(result, frame, base, rain, lightning):
    with threadpool_limits(limits=2):
        rp, ra = rain_predict(base, rain, frame); lp = predict_bundle(lightning, frame)
    thresholds = {r['horizon_hours']: r['threshold'] for r in rain['scope']['rows'] if r['model'] == 'TenYearPlusRadarCorrection'}
    for i, station in enumerate(frame.STN):
        target = result['forecasts'][str(int(station))]
        for j, h in enumerate([1, 2, 4]):
            target[f'rain_probability_{60*h}m'] = float(rp[i, j]); target[f'rain_amount_mm_{60*h}m'] = float(ra[i, j])
            target[f'rain_occurrence_{60*h}m'] = bool(rp[i, j] >= thresholds[h])
        for j, name in enumerate(lightning['target_order']):
            target['probability_'+name] = float(lp[i, j])
        for minutes in [30, 60]:
            name = f'{minutes}m_within50km'; index = lightning['target_order'].index(name)
            target['occurrence_'+name] = bool(lp[i, index] >= lightning['thresholds'][index])


def store_raw(store, config, out, request):
    raw_zip = io.BytesIO()
    with zipfile.ZipFile(raw_zip, 'w', compression=zipfile.ZIP_STORED) as zipped:
        for file in sorted((out/'raw').glob('*')):
            zipped.write(file, 'raw/'+file.name)
        zipped.writestr('manifest.json', json.dumps(collector.LEDGER))
    return store.write(config['raw_folder_id'], 'raw-'+request['id']+'-'+uuid.uuid4().hex[:8]+'.zip', raw_zip.getvalue(), 'application/zip', kind='raw24h')


def retraining_due(request):
    return request.get('action') in ('retrain', 'predict_retrain')



def correct_three_hour_lightning(result, state, events, store, config, request):
    """Learn a bounded probability offset from mature, out-of-time 180m outcomes."""
    from scipy.special import expit, logit
    from scipy.optimize import minimize_scalar
    from sklearn.metrics import brier_score_loss
    from horizon_extension import bundle
    key = 'probability_180m_within50km'
    label = 'y6_180m_within50km'
    cols = ['lightning180_raw', 'lightning180_lower', 'lightning180_upper', label]
    for col in cols:
        if col not in state:
            state[col] = np.nan
    now = pd.Timestamp(result['prediction_time']).tz_localize(None)
    e = events.copy()
    if not e.empty:
        e['time'] = pd.to_datetime(e.time, utc=True).dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
    pending = state[label].isna() & (state.time >= now-pd.Timedelta(hours=6)) & (state.time+pd.Timedelta(hours=3,minutes=10) <= now)
    for i, row in state[pending].iterrows():
        subset = e[(e.time > row.time) & (e.time <= row.time+pd.Timedelta(hours=3))] if not e.empty else e
        if subset.empty:
            state.loc[i,label] = 0.
        else:
            a,b = np.deg2rad(subset.latitude.to_numpy()),np.deg2rad(row.latitude)
            d = 2*6371.0088*np.arcsin(np.sqrt(np.minimum(1,np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(subset.longitude.to_numpy()-row.longitude)/2)**2)))
            state.loc[i,label] = float((d<=50).any())
    model = bundle()
    threshold = float(model['heads']['180m_within50km']['threshold'])
    version = str(model['version'])
    filename = 'lightning180-correction.json'
    saved = store.read(config['review_folder_id'],filename)
    active = json.loads(saved) if saved else {}
    offset = float(active.get('offset',0)) if active.get('extension_version') == version else 0.
    report = {'status':'scheduled_daily','offset':offset,'extension_version':version}
    def predict(data, value):
        return np.clip(expit(logit(np.clip(data.lightning180_raw.to_numpy(),1e-6,1-1e-6))+value),data.lightning180_lower.to_numpy(),data.lightning180_upper.to_numpy())
    if retraining_due(request):
        known = state.dropna(subset=cols).copy()
        days = sorted(known.time.dt.normalize().unique())
        report['status'] = 'waiting_for_validation'
        if len(days)>=4:
            gate = known[known.time.dt.normalize().isin(days[-3:])]
            train = known[known.time+pd.Timedelta(hours=3)<gate.time.min()]
            if len(train)>=24 and len(gate)>=200 and all((d[label].value_counts().reindex([0.,1.],fill_value=0)>=5).all() for d in (train,gate)):
                y = train[label].to_numpy()
                opt = minimize_scalar(lambda v: brier_score_loss(y,predict(train,v))+.001*v*v,bounds=(-2,2),method='bounded')
                if opt.success:
                    truth = gate[label].to_numpy().astype(bool)
                    def metrics(p):
                        hit=p>=threshold
                        tp=int((hit&truth).sum()); fp=int((hit&~truth).sum()); fn=int((~hit&truth).sum())
                        return dict(brier=float(brier_score_loss(truth,p)),csi=tp/max(1,tp+fp+fn),pod=tp/max(1,tp+fn),far=fp/max(1,tp+fp))
                    before,after=metrics(predict(gate,offset)),metrics(predict(gate,float(opt.x)))
                    report.update(active=before,candidate=after,train_rows=len(train),gate_rows=len(gate))
                    accepted=after['brier']<before['brier']-1e-6 and after['csi']>=before['csi'] and after['pod']>=before['pod'] and after['far']<=before['far']
                    report['status']='candidate_accepted' if accepted else 'candidate_rejected'
                    if accepted:
                        offset=float(opt.x)
                        store.write(config['review_folder_id'],filename,json.dumps(dict(offset=offset,extension_version=version,report=report)).encode(),'application/json',replace=True,kind='active-correction')
    for f in result['forecasts'].values():
        if key not in f:
            continue
        raw=float(f[key])
        a,b=(float(f['probability_180m_'+band]) for band in ('0_30km','30_50km'))
        intersection=max(0.,float(f['probability_120m_0_30km'])+float(f['probability_120m_30_50km'])-float(f['probability_120m_within50km']))
        lower=max(a,b,float(f['probability_120m_within50km']))
        upper=max(lower,min(1.,a+b-intersection))
        mask=(state.STN==int(f['STN']))&(state.time==now)&state.lightning180_raw.isna()
        state.loc[mask,cols[:3]]=[raw,lower,upper]
        corrected=float(np.clip(expit(logit(np.clip(raw,1e-6,1-1e-6))+offset),lower,upper)) if offset else raw
        f[key]=corrected
        f['occurrence_180m_within50km']=bool(corrected>=threshold)
    report['offset']=offset
    return report


def execute(request, store=None, out=None):
    config = json.loads((HERE/'storage-config.json').read_text())
    out = pathlib.Path(out) if out is not None else pathlib.Path('live-output')
    store = store or GitHubStore(config, out)
    out = pathlib.Path(out) if out is not None else pathlib.Path('live-output')
    out.mkdir(exist_ok=True); (out/'raw').mkdir(exist_ok=True)
    collector.OUT = out
    collector.LEDGER.clear()
    store.expire_raw()
    pointer_raw = store.read(config['models_folder_id'], 'current-models.json')
    pointer = json.loads(pointer_raw) if pointer_raw else {'archive_name': 'plan1-initial-models.zip', 'version': 'initial-plan1'}
    archive = store.read(config['models_folder_id'], pointer['archive_name'])
    if archive is None or (pointer.get('sha256') and hashlib.sha256(archive).hexdigest() != pointer['sha256']):
        raise RuntimeError('Active GitHub model package missing or hash mismatch')
    with tempfile.TemporaryDirectory() as temp:
        directory = pathlib.Path(temp)
        base, rain, lightning = unpack_models(archive, directory)
        # Collect once using these exact active models. Original native raw bytes are preserved.
        original = collector.HERE
        collector.HERE = directory
        for name in ['stations.json', 'rings.npz']:
            (directory/name).write_bytes((HERE/name).read_bytes())
        try:
            result = collector.run(request)
        except Exception:
            if any((out/'raw').iterdir()):
                store_raw(store, config, out, request)
            raise
        finally:
            collector.HERE = original
        store_raw(store, config, out, request)
        features = pd.read_parquet(out/'features.parquet')
        surface = pd.read_parquet(out/'surface-window.parquet')
        events = pd.read_parquet(out/'lightning-window.parquet')
        old_state = store.read(config['review_folder_id'], 'online-observations.parquet')
        previous = pd.read_parquet(io.BytesIO(old_state)) if old_state else None
        state = complete_labels(previous, features, surface, events, result['prediction_time'])
        stream = io.BytesIO(); state.to_parquet(stream, index=False)
        store.write(config['review_folder_id'], 'online-observations.parquet', stream.getvalue(), replace=True, kind='derived-training-state')
        training = {'status': 'scheduled_daily', 'message': '재학습은 매일03:00 KST에 수행합니다.'}
        if retraining_due(request):
            training = {'status': 'waiting_for_validation', 'message': '성숙 정답과 독립 검증 사례를 누적 중입니다.'}
            try:
                # Do not download large historical seeds until there is enough new holdout data.
                label_names = [f'mm_{h}h' for h in [1, 2, 4]]+['y6_'+target for target in lightning['target_order']]
                known = state.dropna(subset=[c for c in label_names if c in state])
                if all(c in state for c in label_names) and len(known) >= 224 and pd.to_datetime(known.time).dt.normalize().nunique() >= 4:
                    seed_rain = store.read(config['seed_folder_id'], 'rain_horizons_learning.parquet')
                    seed_lightning = store.read(config['seed_folder_id'], 'lightning_ranges6_learning.parquet')
                    if seed_rain is None or seed_lightning is None:
                        raise RuntimeError('Historical training seeds are missing')
                    training, candidates = train_candidates(base, rain, lightning, state, pd.read_parquet(io.BytesIO(seed_rain)), pd.read_parquet(io.BytesIO(seed_lightning)), result['prediction_time'])
                    if candidates is not None:
                        candidate_rain, candidate_lightning = candidates
                        if training['status'] == 'candidate_accepted':
                            content = model_archive(base, candidate_rain, candidate_lightning)
                            name = 'plan1-'+request['id']+'.zip'
                            store.write(config['models_folder_id'], name, content, 'application/zip', kind='accepted-model')
                            pointer = {'archive_name': name, 'version': request['id'], 'sha256': hashlib.sha256(content).hexdigest()}
                            # Update one pointer only after both candidate models passed and the immutable ZIP exists.
                            store.write(config['models_folder_id'], 'current-models.json', json.dumps(pointer).encode(), 'application/json', replace=True, kind='active-pointer')
                            apply_forecasts(result, features, base, candidate_rain, candidate_lightning)
                else:
                    training.update(known_rows=len(known), required='at least224 mature rows across4dates; then class-diverse holdout checks')
            except Exception as exc:
                training = {'status': 'training_failed_existing_models_kept', 'message': '재학습 실패로 기존 모델을 유지합니다.', 'error_type': type(exc).__name__}
        from horizon_extension import apply_extension
        result = apply_extension(result, features)
        try:
            training['lightning180_correction'] = correct_three_hour_lightning(result, state, events, store, config, request)
            stream = io.BytesIO(); state.to_parquet(stream,index=False)
            store.write(config['review_folder_id'],'online-observations.parquet',stream.getvalue(),replace=True,kind='derived-training-state')
        except Exception as exc:
            training['lightning180_correction'] = {'status':'correction_failed','error_type':type(exc).__name__}
        # Selected rain is applied last so old extensions/retraining cannot overwrite it.
        from selected_rain_runtime import apply_selected
        result = apply_selected(result, features, out)
        try:
            from adaptive_rain import update as update_rain
            training['selected_rain_correction'] = update_rain(result,state,surface,store,config,retraining_due(request))
            stream=io.BytesIO(); state.to_parquet(stream,index=False)
            store.write(config['review_folder_id'],'online-observations.parquet',stream.getvalue(),replace=True,kind='derived-training-state')
        except Exception as exc:
            training['selected_rain_correction']={'status':'correction_failed','error_type':type(exc).__name__}
        try:
            from nightly_unet import run as nightly_unet
            training['unet_fine_tuning']=nightly_unet(result,out,surface,store,config,retraining_due(request))
        except Exception as exc:
            training['unet_fine_tuning']={'status':'training_failed_existing_models_kept','error_type':type(exc).__name__}
        version = pointer['version']
        if result.get('rain_model_selection_version'):
            version += '|rain:' + result['rain_model_selection_version']
        result['training'] = training; result['model_version'] = version; result['storage'] = 'GitHub Actions'; result['raw_retention_hours'] = 24
        result['calculated_at'] = dt.datetime.now(collector.KST).isoformat()
        if retraining_due(request):
            store.write(config['review_folder_id'], 'latest-training-report.json', json.dumps(result, ensure_ascii=False).encode(), 'application/json', replace=True, kind='training-report')
        store.write(config['review_folder_id'], 'latest-result.json', json.dumps(result, ensure_ascii=False).encode(), 'application/json', replace=True, kind='latest-prediction')
        store.export_checkpoint()
        return result


def main():
    path = pathlib.Path(os.environ.get('WEATHER_REQUEST_FILE', str(HERE/'request.json')))
    dispatched_id = os.environ.get('WEATHER_REQUEST_ID', '')
    if dispatched_id:
        if len(dispatched_id) != 32 or any(c not in '0123456789abcdef' for c in dispatched_id):
            raise ValueError('Invalid dispatched request ID')
        stamp = os.environ['WEATHER_REQUESTED_AT']
        if dt.datetime.fromisoformat(stamp).tzinfo is None:
            raise ValueError('Dispatched request timestamp requires timezone')
        request = {'id': dispatched_id, 'requested_at': stamp, 'action': 'predict', 'trigger': 'manual'}
    elif path.exists() and os.environ.get('WEATHER_TRIGGER') != 'hourly':
        request = json.loads(path.read_text())
    else:
        request = {'id': uuid.uuid4().hex, 'requested_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'action': 'predict', 'trigger': 'hourly'}
    if os.environ.get('WEATHER_ACTION'):
        request['action'] = os.environ['WEATHER_ACTION']
    out = pathlib.Path(os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output')); out.mkdir(parents=True, exist_ok=True)
    try:
        result = execute(request, out=out)
    except Exception as exc:
        message = str(exc) if isinstance(exc, collector.ProviderError) else '처리 실패: '+type(exc).__name__
        result = {'status': 'error', 'request_id': request.get('id'), 'message': message}
    (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (out/'manifest.json').write_text(json.dumps(collector.LEDGER, indent=2), encoding='utf-8')
    print(json.dumps({k: result[k] for k in ['status', 'request_id'] if k in result}, ensure_ascii=False))
    if result.get('status') != 'success':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
# END: jeraldinekr-max hourly and manual two-model collection learning pipeline
