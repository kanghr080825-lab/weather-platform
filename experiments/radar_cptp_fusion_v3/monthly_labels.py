"""Collect bounded hourly lightning responses; empty/malformed/error is never absence."""
import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))


def parse_response(raw, start, stop):
    text = raw.decode('utf-8-sig', errors='strict').strip()
    if not text.startswith('#START7777') or not text.endswith('#7777END'):
        raise ValueError('Unrecognized or truncated response envelope')
    if re.search(r'(?i)(error|auth|denied|<html|오류)', text):
        raise ValueError('API error response')
    hits = set()
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        x = line.split()
        if len(x) < 7 or not x[0].isdigit():
            raise ValueError('Unrecognized lightning record')
        stamp = dt.datetime.fromisoformat(x[1]+'T'+x[2])
        if stamp.tzinfo is None:
            raise ValueError('Naive lightning timestamp')
        stamp = stamp.astimezone(KST)
        lon,lat = float(x[5]),float(x[6])
        if not (-180<=lon<=180 and -90<=lat<=90) or not start<=stamp<stop:
            raise ValueError('Invalid coordinates or out-of-window record')
        a,b = map(math.radians,(37.0906,lat))
        dy,dx = math.radians(lat-37.0906),math.radians(lon-127.0297)
        v = math.sin(dy/2)**2+math.cos(a)*math.cos(b)*math.sin(dx/2)**2
        if 12742*math.asin(min(1,math.sqrt(v))) <= 50:
            hits.add((x[0],stamp.isoformat(),lon,lat))
    return len(hits)


def collect_labels(rows, out):
    folder = out / 'lightning-raw'
    folder.mkdir()
    key = os.environ['KMA_API_KEY'].strip()
    def fetch(start):
        stop = start+dt.timedelta(hours=1)
        stamp = start.strftime('%Y%m%d%H%M')
        params = dict(tm1=stamp,tm2=(stop-dt.timedelta(minutes=1)).strftime('%Y%m%d%H%M'),authKey=key)
        url = 'https://apihub.kma.go.kr/api/typ01/url/lgt_kma_nx1.php?'+urllib.parse.urlencode(params)
        for attempt in range(3):
            try:
                req = urllib.request.Request(url,headers={'User-Agent':'weather-platform-fusion-month-v2'})
                with urllib.request.urlopen(req,timeout=60) as response:
                    raw = response.read(16*1024*1024+1)
                if len(raw)>16*1024*1024:
                    raise ValueError('Oversize response')
                count = parse_response(raw,start,stop)
                # Raw files are evidence, never store a response echoing credentials.
                if key.encode() in raw:
                    raise ValueError('Credential echo in response')
                with gzip.open(folder/(stamp+'.txt.gz'),'xb') as f:
                    f.write(raw)
                return dict(start_kst=start.isoformat(),date=stamp[:8],hour=start.hour,
                            valid=True,local_events=count,sha256=hashlib.sha256(raw).hexdigest(),error='')
            except Exception as error:
                if attempt<2:
                    time.sleep(2*(attempt+1))
                else:
                    return dict(start_kst=start.isoformat(),date=stamp[:8],hour=start.hour,
                                valid=False,local_events=None,error=type(error).__name__)
    starts = [dt.datetime(2025,7,d,h,tzinfo=KST) for d in range(1,32) for h in range(9,15)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(fetch,starts))
    (out/'lightning-coverage.json').write_text(json.dumps(reports,indent=2))
    revised = []
    for original in rows:
        row = dict(original)
        day = row['date']
        hours = [r for r in reports if r['date']==day]
        complete = len(hours)==6 and all(r['valid'] for r in hours)
        actual = any(r['local_events']>0 for r in hours) if complete else None
        if original.get('verified_for_score')=='True' and complete:
            if (original['observed_lightning_09_to_15']=='True') != actual:
                raise ValueError('Recovered lightning label failed raw reproduction: '+day)
        row['archive_coverage_09_to_15'] = str(complete)
        row['observed_lightning_09_to_15'] = str(actual) if complete else ''
        row['verified_for_score'] = str(complete and row.get('predicted') in ('True','False'))
        revised.append(row)
    with (out/'monthly-cptp-labels.csv').open('x',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=list(revised[0]))
        writer.writeheader()
        writer.writerows(revised)
    print('MONTHLY_LIGHTNING',json.dumps(dict(valid_hours=sum(r['valid'] for r in reports),
          expected_hours=186,verified_cptp_days=sum(r['verified_for_score']=='True' for r in revised))),flush=True)
    return revised
