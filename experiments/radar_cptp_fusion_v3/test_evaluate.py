import unittest
import numpy as np
from evaluate import observed_mask, threshold, metrics


class ObservationTests(unittest.TestCase):
    def test_official_observation_codes(self):
        self.assertEqual(observed_mask(np.array([-30000,-25000,-20000,0,4000,5000])).tolist(),
                         [False,False,True,True,True,True])

    def test_threshold_boundaries(self):
        self.assertEqual([threshold(x) for x in (0,.999,1,99.999,100)], [50,50,45,45,40])

    def test_counts(self):
        rows=[dict(date=str(i),actual=a,north_up=dict(M1=p))
              for i,(a,p) in enumerate([(True,True),(False,True),(True,False),(False,False)])]
        result=metrics(rows,'M1','north_up')
        self.assertEqual([result[k] for k in ('TP','FP','FN','TN')],[1,1,1,1])
        self.assertEqual(result['CSI'],1/3)
