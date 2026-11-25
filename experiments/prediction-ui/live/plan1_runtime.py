# BEGIN: jeraldinekr-max frozen plan1 rain and lightning runtime
import joblib
import numpy as np
from scipy.special import expit, logit


def coherent(p):
    p = np.asarray(p, dtype='float64')
    a, b, c = p.T
    ab, bc, abc = (a+b)/2, (b+c)/2, (a+b+c)/3
    return np.column_stack([np.minimum(np.minimum(a, ab), abc), np.maximum(np.minimum(ab, abc), np.minimum(b, bc)), np.maximum(np.maximum(c, bc), abc)])


def rain_base(bundle, frame):
    x = frame[bundle['features']].to_numpy(dtype='float32')
    values = []
    for h in bundle['horizons']:
        p = np.sum([bundle['weights'][name]*model.predict_proba(x)[:, 1] for name, model in bundle['classifiers'][h].items()], axis=0)
        if bundle['classifier_variant'] == 'sigmoid':
            p = bundle['calibrators'][h].predict_proba(logit(np.clip(p, 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
        values.append(p)
    probability = coherent(np.column_stack(values))
    amounts = []
    for j, h in enumerate(bundle['horizons']):
        choice = bundle['regression_choice'][h]
        model = bundle['regressors'][h]['PoissonAll' if choice == 'PoissonAll' else 'PositivePoisson']
        a = np.maximum(model.predict(x), 0)
        amounts.append(a if choice == 'PoissonAll' else probability[:, j]*a)
    return probability, coherent(np.column_stack(amounts))


def offset_predict(bundle, p, frame):
    z = bundle['scaler'].transform(bundle['imputer'].transform(frame[bundle['features']].to_numpy(dtype='float64')))
    return expit(logit(np.clip(p, 1e-5, 1-1e-5))+np.column_stack([np.ones(len(z)), z])@bundle['coefficients'])


def rain_predict(base, correction, frame):
    p, a = rain_base(base, frame)
    x = frame[correction['radar_features']].to_numpy(dtype='float32')
    pc = [offset_predict(correction['probability_corrections'][h], p[:, j], frame) for j, h in enumerate([1, 2, 4])]
    ac = [np.maximum(a[:, j]+correction['amount_residual_models'][h].predict(x), 0) for j, h in enumerate([1, 2, 4])]
    return coherent(np.column_stack(pc)), coherent(np.column_stack(ac))


def load_models(folder):
    return (joblib.load(folder/'rain-observations.joblib'), joblib.load(folder/'rain-radar-correction.joblib'), joblib.load(folder/'model.joblib'))
# END: jeraldinekr-max frozen plan1 rain and lightning runtime
