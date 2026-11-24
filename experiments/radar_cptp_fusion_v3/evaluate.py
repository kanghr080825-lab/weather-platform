"""Standalone experiment. Never imports or writes production modules or source inputs."""
import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).parent
OUT = Path(os.environ.get('FUSION_OUTPUT', 'fusion-output'))
ORIENTATIONS = ('north_up', 'south_up')


def threshold(value):
    return 50 if value < 1 else 45 if value < 100 else 40


def observed_mask(values):
    # KMA CMX format: -20000 is minimum in observed area; -25000/-30000 are NULL.
    return values >= -20000


def metrics(rows, model, orientation):
    counts = dict(TP=0, FP=0, FN=0, TN=0)
    for row in rows:
        pred = row[orientation][model]
        actual = row['actual']
        counts['TP' if pred and actual else 'FP' if pred else 'FN' if actual else 'TN'] += 1
    tp, fp, fn = (counts[k] for k in ('TP', 'FP', 'FN'))
    ratio = lambda a, b: a / b if b else None
    return dict(n=len(rows), days=[r['date'] for r in rows], **counts,
                POD=ratio(tp, tp+fn), FAR=ratio(fp, tp+fp), CSI=ratio(tp, tp+fp+fn))


def read_csv(folder, name):
    paths = list(Path(folder).rglob(name))
    if len(paths) != 1:
        raise ValueError(f'Expected one {name}, found {len(paths)}')
    return list(csv.DictReader(paths[0].open(encoding='utf-8-sig', newline='')))


def write_csv(name, rows):
    if not rows:
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with (OUT / name).open('x', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    import numpy as np
    from pyproj import CRS, Transformer
    OUT.mkdir(exist_ok=False)
    protocol = json.loads((ROOT / 'protocol.json').read_text(encoding='utf-8'))
    (OUT / 'protocol.json').write_text(json.dumps(protocol, indent=2), encoding='utf-8')
    provenance = []
    for path in sorted(Path('input').rglob('*')):
        if path.is_file():
            provenance.append(dict(path=str(path), bytes=path.stat().st_size,
                                   sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    (OUT / 'input-manifest.json').write_text(json.dumps(provenance, indent=2))
    from monthly_labels import collect_labels
    cp_rows = read_csv('input/cptp', 'cptp-recovered-daily.csv')
    cp_rows = collect_labels(cp_rows, OUT)
    cp = {r['date']: r for r in cp_rows}
    if len(cp) != len(cp_rows):
        raise ValueError('Duplicate CPTP dates')
    old = read_csv('input/benchmark', 'radar-frames.csv')
    old_map = {r['timestamp_kst']: r for r in old}
    if len(old_map) != len(old):
        raise ValueError('Duplicate legacy radar timestamps')
    prior_path = next(Path('input/benchmark').rglob('benchmark-summary.json'))
    prior = json.loads(prior_path.read_text())
    required = prior['strict_paired_days']
    assert required == ['20250701', '20250702', '20250704', '20250705', '20250706', '20250707']
    crs = CRS.from_proj4('+proj=lcc +lat_1=30 +lat_2=60 +lat_0=38 +lon_0=126 +datum=WGS84 +units=m +no_defs')
    ox, oy = Transformer.from_crs('EPSG:4326', crs, always_xy=True).transform(127.0297, 37.0906)
    col = round(1121 + ox/500)
    centers = dict(north_up=round(1681-oy/500), south_up=round(1681+oy/500))
    masks = {}
    for orient, row in centers.items():
        x0, x1, y0, y1 = col-100, col+101, row-100, row+101
        yy, xx = np.ogrid[y0:y1, x0:x1]
        masks[orient] = (x0, x1, y0, y1, (xx-col)**2+(yy-row)**2 <= 10000)
    key = os.environ['KMA_API_KEY'].strip()
    if not key:
        raise ValueError('Missing KMA key')

    def fetch(stamp):
        url = 'https://apihub.kma.go.kr/api/typ04/url/rdr_cmp_file.php?' + urllib.parse.urlencode(
            dict(tm=stamp, data='bin', cmp='cmx', authKey=key))
        for attempt in range(3):
            try:
                request = urllib.request.Request(url, headers={'User-Agent': 'weather-platform-fusion-v1'})
                with urllib.request.urlopen(request, timeout=65) as response:
                    payload = response.read()
                raw = gzip.decompress(payload)
                if len(raw) != 1024+2305*2881*2:
                    raise ValueError('Unexpected CMX decoded length')
                array = np.frombuffer(raw, dtype='<i2', offset=1024).reshape(2881, 2305)
                result = dict(timestamp_kst=stamp, compressed_sha256=hashlib.sha256(payload).hexdigest(),
                              decoded_sha256=hashlib.sha256(raw).hexdigest(), error='')
                for orient, (x0,x1,y0,y1,mask) in masks.items():
                    values = array[y0:y1,x0:x1][mask]
                    valid = observed_mask(values)
                    result[orient+'_valid_cells'] = int(valid.sum())
                    # A partially unobserved ROI cannot certify absence of >= threshold cells.
                    result[orient+'_roi_complete'] = bool(valid.all())
                    for level in (40,45,50):
                        result[f'{orient}_ge{level}_cells'] = int(np.count_nonzero(valid & (values >= level*100)))
                return result
            except Exception as error:
                if attempt < 2:
                    time.sleep(2*(attempt+1))
                else:
                    # Never serialize URLs/exceptions containing authKey.
                    return dict(timestamp_kst=stamp, error=type(error).__name__)

    # Recollect every first-week timestamp including day 1: do not fabricate 40/50 from 45.
    # Additional July days are fetched only when recovered labels and CPTP are verified.
    dates = sorted(set(f'202507{i:02d}' for i in range(1,8)) | {
        d for d,r in cp.items() if r.get('verified_for_score') == 'True'})
    frames = []
    for day in dates:
        start = dt.datetime.strptime(day+'0900', '%Y%m%d%H%M')
        stamps = [(start+dt.timedelta(minutes=5*i)).strftime('%Y%m%d%H%M') for i in range(72)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            records = list(pool.map(fetch, stamps))
        frames.extend(records)
        print('DOWNLOAD', day, sum(not r['error'] for r in records), '/72', flush=True)
        # Checkpoint each day, separate immutable files survive later failure.
        write_csv(f'radar-{day}.csv', records)
    write_csv('radar-frames-40-45-50.csv', frames)
    mismatches = []
    for row in frames:
        legacy = old_map.get(row['timestamp_kst'])
        if row['error'] or not legacy:
            continue
        for orient in ORIENTATIONS:
            k = orient+'_ge45_cells'
            if int(legacy[k]) != row[k]:
                mismatches.append(dict(timestamp=row['timestamp_kst'], orientation=orient, legacy=legacy[k], new=row[k]))
    (OUT / 'legacy-45-reproduction.json').write_text(json.dumps(dict(
        compared_frames=sum(not r['error'] and r['timestamp_kst'] in old_map for r in frames),
        mismatches=mismatches), indent=2))
    daily = []
    for i in range(1,32):
        day = f'202507{i:02d}'
        c = cp.get(day, {})
        reasons = []
        try:
            value = float(c.get('CPTP', ''))
            if not math.isfinite(value) or value < 0:
                raise ValueError()
        except (ValueError, TypeError):
            value = None
            reasons.append('CPTP_missing_or_invalid')
        if c.get('verified_for_score') != 'True' or c.get('observed_lightning_09_to_15') not in ('True','False'):
            reasons.append('lightning_or_CPTP_not_verified_in_recovery')
        rr = [r for r in frames if r['timestamp_kst'].startswith(day)]
        complete = len(rr) == 72 and all(not r['error'] for r in rr)
        if not complete:
            reasons.append('radar_missing_or_incomplete')
        # Positive detections can survive partial coverage, but zero counts cannot be negatives.
        if complete and any(not r[o+'_roi_complete'] for r in rr for o in ORIENTATIONS):
            reasons.append('ROI_contains_missing_cells')
        record = dict(date=day, CPTP=value, threshold_dbz=threshold(value) if value is not None else None,
                      actual=c.get('observed_lightning_09_to_15') == 'True' if c.get('observed_lightning_09_to_15') in ('True','False') else None,
                      included=not reasons, exclusion_reasons=reasons, radar_frames=len(rr))
        if not reasons:
            for orient in ORIENTATIONS:
                detect = lambda t: any(r[f'{orient}_ge{t}_cells'] > 0 for r in rr)
                record[orient] = dict(M1=detect(45), M2=value >= 1,
                                      M3=detect(45) and value >= 1, M4=detect(threshold(value)))
        daily.append(record)
    six = [r for r in daily if r['date'] in required and r['included']]
    month = [r for r in daily if r['included']]
    scores = {scope: {o: {m: metrics(rows,m,o) for m in ('M1','M2','M3','M4')} for o in ORIENTATIONS}
              for scope, rows in [('six_day_common',six),('july_available_common',month)]}
    summary = dict(protocol=protocol, daily=daily, scores=scores,
                   expected_six_days=required, six_day_complete=len(six)==6,
                   month_days=len(month), legacy_45_mismatches=len(mismatches),
                   coordinates=dict(col=col, candidate_rows=centers, verified=False),
                   month_limitation='New hourly lightning collected for all 31 days; only six validated hourly responses plus finite recovered CPTP and complete radar qualify. Missing CPTP remains excluded. Monthly common-set results are not all-31-day performance.')
    (OUT / 'results.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    flat = [dict(scope=s, orientation=o, model=m, **{k:v for k,v in score.items() if k!='days'})
            for s,oscores in scores.items() for o,mscores in oscores.items() for m,score in mscores.items()]
    write_csv('metrics.csv',flat)
    write_csv('daily-decisions.csv',[{**{k:v for k,v in r.items() if k not in ORIENTATIONS},
              **{o+'_'+m:r.get(o,{}).get(m) for o in ORIENTATIONS for m in ('M1','M2','M3','M4')}} for r in daily])
    print('RESULT',json.dumps(summary),flush=True)
    if mismatches or len(six)!=6:
        raise SystemExit('Reproduction or common-six-day check failed; inspect preserved artifacts')


if __name__ == '__main__':
    main()
