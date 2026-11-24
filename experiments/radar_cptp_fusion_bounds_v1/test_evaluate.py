import unittest
from evaluate import bounds


class BoundsTests(unittest.TestCase):
    def test_unknown_is_range_not_imputed_negative(self):
        rows=[dict(date='a',actual=True,north_up=dict(M1=True)),dict(date='b',actual=False,north_up=dict(M1=None))]
        b=bounds(rows,'north_up','M1')
        self.assertEqual(b['n'],2)
        self.assertEqual(b['bounds']['FP'],[0,1])
        self.assertEqual(b['bounds']['TN'],[0,1])
        self.assertEqual(b['bounds']['CSI'],[.5,1])
        self.assertEqual(b['unknown_negative_days'],1)
