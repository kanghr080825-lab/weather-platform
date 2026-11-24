import datetime as dt
import unittest
from monthly_labels import parse_response, KST


class LabelsTests(unittest.TestCase):
    def test_only_valid_empty_envelope_is_negative(self):
        start=dt.datetime(2025,7,1,9,tzinfo=KST)
        self.assertEqual(parse_response(b'#START7777\n#7777END',start,start+dt.timedelta(hours=1)),0)
        for payload in (b'',b'<html>error</html>',b'#START7777\n',b'#START7777\nBAD\n#7777END'):
            with self.assertRaises(ValueError):
                parse_response(payload,start,start+dt.timedelta(hours=1))

    def test_time_and_location(self):
        start=dt.datetime(2025,7,1,9,tzinfo=KST)
        raw=b'#START7777\n1 2025-07-01 09:30:00+09:00 2 shape 127.0297 37.0906\n#7777END'
        self.assertEqual(parse_response(raw,start,start+dt.timedelta(hours=1)),1)
        with self.assertRaises(ValueError):
            parse_response(raw,start+dt.timedelta(hours=1),start+dt.timedelta(hours=2))
