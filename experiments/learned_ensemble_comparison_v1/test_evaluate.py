import datetime as dt
import hashlib,json,unittest
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from evaluate import adjust,score,parse_lightning,KST
from frozen_inference import predict_bundle


class PairedTests(unittest.TestCase):
    def test_existing_model_prediction_parity(self):
        folder=Path(__file__).parent
        snapshot=json.loads((folder/'snapshot.json').read_text())
        self.assertEqual(hashlib.sha256((folder/'frozen-model.joblib').read_bytes()).hexdigest(),snapshot['model_sha256'])
        b=joblib.load(folder/'frozen-model.joblib');f=np.load(folder/'model-parity-fixture.npz')
        p=predict_bundle(b,pd.DataFrame(f['x'],columns=b['features']))
        np.testing.assert_allclose(p,f['expected'],rtol=1e-7,atol=1e-7)

    def test_fixed_odds_adjustment(self):
        self.assertAlmostEqual(float(adjust(.5,0)),1/3)
        self.assertAlmostEqual(float(adjust(.5,1)),.5)
        self.assertAlmostEqual(float(adjust(.5,99.999)),.5)
        self.assertAlmostEqual(float(adjust(.5,100)),2/3)

    def test_unknown_lightning_never_negative(self):
        start=dt.datetime(2025,7,1,9,tzinfo=KST)
        with self.assertRaises(ValueError):parse_lightning(b'',start,start+dt.timedelta(hours=1))
        self.assertEqual(parse_lightning(b'#START7777\n#7777END',start,start+dt.timedelta(hours=1)),{})

    def test_paired_counts(self):
        y=np.array([True,False,True,False]);p=np.array([True,True,False,False])
        m=score(y,p)
        self.assertEqual([m[k] for k in ('TP','FP','FN','TN')],[1,1,1,1])
        self.assertAlmostEqual(m['CSI'],1/3)
