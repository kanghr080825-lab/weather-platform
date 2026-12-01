"""Write an honest status summary for scheduled and manual runs."""
import json
import os
from pathlib import Path


def summary(result):
    ok = (result.get('status') == 'success' and bool(result.get('forecasts'))
          and bool(result.get('prediction_time')) and bool(result.get('calculated_at')))
    lines = ['## 강수·낙뢰 계산 상태', '', '상태: '+('계산 완료' if ok else '계산 실패'),
             '예측 기준: '+str(result.get('prediction_time', '자료 없음')),
             '계산 시각: '+str(result.get('calculated_at', '자료 없음')),
             '선정 강수 모델: '+str(result.get('rain_model_selection_version', '미적용'))]
    if not ok:
        lines.append('오류: '+str(result.get('message', '실행 로그 확인 필요')))
    lines += ['', '새 계산 실패 시 이전 예측을 최신 결과로 표시하지 않습니다.']
    return '\n\n'.join(lines)+'\n'


if __name__ == '__main__':
    path = Path('live-output/result.json')
    result = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'status': 'error', 'message': '결과 파일 미생성'}
    complete = (result.get('status') == 'success' and bool(result.get('forecasts'))
                and bool(result.get('prediction_time')) and bool(result.get('calculated_at')))
    if result.get('status') == 'success' and not complete:
        result = {'status': 'error', 'request_id': result.get('request_id'),
                  'message': '관측 저장 후 예측 단계가 완료되지 않았습니다. GitHub 실행 로그를 확인해주세요.'}
    if not path.exists() or not complete:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    text = summary(result)
    target = os.environ.get('GITHUB_STEP_SUMMARY')
    if target:
        with open(target, 'a', encoding='utf-8') as stream:
            stream.write(text)
    print(text)
