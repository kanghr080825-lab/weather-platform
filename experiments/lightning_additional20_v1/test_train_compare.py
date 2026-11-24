# BEGIN: jeraldinekr-max additional20 verification
import unittest
import numpy as np
from train_compare import metrics,threshold_for_f1


class EvaluationTests(unittest.TestCase):
    def test_confusion_counts_and_probability_error(self):
        y=np.array([1,0,1,0]);p=np.array([.8,.7,.2,.1])
        m=metrics(y,p,.5)
        self.assertEqual([m[k] for k in ('TP','FP','FN','TN')],[1,1,1,1])
        self.assertAlmostEqual(m['POD'],.5)
        self.assertAlmostEqual(m['FAR'],.5)
        self.assertAlmostEqual(m['CSI'],1/3)
        self.assertAlmostEqual(m['Brier'],(.04+.49+.64+.01)/4)

    def test_validation_threshold(self):
        y=np.array([0,0,1,1]);p=np.array([.1,.2,.7,.8])
        self.assertAlmostEqual(threshold_for_f1(y,p),.7)
# END: jeraldinekr-max additional20 verification
