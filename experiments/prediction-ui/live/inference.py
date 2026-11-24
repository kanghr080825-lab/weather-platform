# BEGIN: jeraldinekr-max live inference identical to trained six-head bundle
import numpy as np
from scipy.special import expit,logit

def predict_rain_bundle(bundle, frame):
    """Use the existing rain ensemble's exact feature order and frozen weights."""
    x = np.ascontiguousarray(frame[bundle['features']].to_numpy(dtype='float32'))
    weights = bundle['weights']
    if set(weights) != set(bundle['models']) or not np.isclose(sum(weights.values()), 1):
        raise ValueError('Rain ensemble weights do not match the saved model')
    return np.sum([weights[name]*model.predict_proba(x)[:, 1] for name, model in bundle['models'].items()], axis=0)
def constraints():
    a=[];b=[]
    def add(row,bound=0):a.append(row);b.append(bound)
    for j in range(3):
        row=np.zeros(6);row[j]=1;row[j+3]=-1;add(row)
    for start in [0,3]:
        for j in [0,1]:
            row=np.zeros(6);row[start+j]=1;row[start+2]=-1;add(row)
        row=np.zeros(6);row[start+2]=1;row[start:start+2]=-1;add(row)
    add(np.array([1,1,-1,-1,-1,1],dtype=float))
    for j in range(6):
        row=np.zeros(6);row[j]=-1;add(row)
        row=np.zeros(6);row[j]=1;add(row,1)
    return np.array(a),np.array(b)

def project(p):
    a,b=constraints();x=np.array(p,dtype='float64',copy=True);dual=np.zeros((len(x),len(a)))
    for iteration in range(300):
        before=x.copy()
        for j,row in enumerate(a):
            y=x+dual[:,j,None]*row
            amount=np.maximum(np.einsum('ij,j->i',y,row)-b[j],0)/np.dot(row,row)
            x=y-amount[:,None]*row;dual[:,j]=amount
        violation=float(np.maximum(x@a.T-b,0).max())
        if np.max(np.abs(x-before))<1e-9 and violation<1e-9:break
    assert violation<1e-7
    return np.clip(x,0,1)

def predict_bundle(bundle,frame,mode='sigmoid'):
    x=np.ascontiguousarray(frame[bundle['features']].to_numpy(dtype='float32'))
    raw=np.column_stack([np.mean([m.predict_proba(x)[:,1] for m in bundle['heads'][target]],axis=0) for target in bundle['target_order']])
    if mode=='raw':return project(raw)
    assert mode=='sigmoid'
    calibrated=np.column_stack([expit(c['slope']*logit(np.clip(raw[:,j],1e-5,1-1e-5))+c['intercept']) for j,c in enumerate(bundle['calibrators'])])
    return project(calibrated)

# END: jeraldinekr-max live inference identical to trained six-head bundle
