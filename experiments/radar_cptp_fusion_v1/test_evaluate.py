import unittest
from evaluate import threshold, metrics


class ProtocolTests(unittest.TestCase):
    def test_prespecified_threshold_boundaries(self):
        self.assertEqual([threshold(x) for x in (0, .999, 1, 99.999, 100, 400)],
                         [50,50,45,45,40,40])

    def test_confusion_matrix(self):
        rows = [dict(date=str(i), actual=a, north_up=dict(M1=p))
                for i,(a,p) in enumerate([(True,True),(False,True),(True,False),(False,False)])]
        result = metrics(rows,'M1','north_up')
        self.assertEqual([result[k] for k in ('TP','FP','FN','TN')],[1,1,1,1])
        self.assertEqual(result['POD'],.5)
        self.assertEqual(result['FAR'],.5)
        self.assertEqual(result['CSI'],1/3)

    def test_no_samples_are_not_negative_or_perfect(self):
        result = metrics([],'M1','north_up')
        self.assertEqual(result['n'],0)
        self.assertIsNone(result['POD'])
        self.assertIsNone(result['FAR'])
        self.assertIsNone(result['CSI'])
