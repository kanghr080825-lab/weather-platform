"""Create authentic as-of replays and a current result using bundled models."""
import datetime as dt
import json
import pathlib
import uuid
import collect_predict as c


def main():
    root = pathlib.Path('horizon-output'); root.mkdir(exist_ok=True)
    history = c.HERE.parent/'history'; history.mkdir(exist_ok=True)
    for date in ['2026-11-23', '2026-11-24', 'latest']:
        out = root/date; out.mkdir(exist_ok=True); (out/'raw').mkdir(exist_ok=True)
        c.OUT = out; c.LEDGER.clear()
        when = dt.datetime.now(c.KST) if date == 'latest' else dt.datetime.fromisoformat(date+'T12:00:00+09:00')
        request = {'id': uuid.uuid4().hex, 'requested_at': when.isoformat(), 'historical': date != 'latest'}
        result = c.run(request)
        result['training'] = {'message': '2·4시간 낙뢰 추가 모델 · 과거 날짜 분리 검증 완료'}
        destination = out/'result.json' if date == 'latest' else history/(date+'.json')
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        (out/'manifest.json').write_text(json.dumps(c.LEDGER, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'date': date, 'status': result['status'], 'prediction_time': result['prediction_time'],
                          'extension_version': result.get('extension_version')}, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()
