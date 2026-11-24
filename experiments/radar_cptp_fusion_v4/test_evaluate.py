import unittest
from evaluate import conjunction,detect


class MissingSafeTests(unittest.TestCase):
    def test_and_with_unknown(self):
        self.assertIs(conjunction(None,False),False)
        self.assertIsNone(conjunction(None,True))
        self.assertIsNone(conjunction(True,None))
        self.assertIs(conjunction(True,True),True)

    def test_missing_is_unknown_but_confirmed_hit_is_true(self):
        self.assertIsNone(detect([],'north_up',45))
        r=dict(timestamp_kst='202507010900',error='',north_up_ge45_cells='0',north_up_roi_complete='False')
        self.assertIsNone(detect([r],'north_up',45))
        r['north_up_ge45_cells']='1'
        self.assertIs(detect([r],'north_up',45),True)

    def test_negative_requires_all_unique_complete_frames(self):
        rows=[dict(timestamp_kst=str(i),error='',north_up_ge45_cells='0',north_up_roi_complete='True') for i in range(72)]
        self.assertIs(detect(rows,'north_up',45),False)
        rows[-1]['north_up_roi_complete']='False'
        self.assertIsNone(detect(rows,'north_up',45))
