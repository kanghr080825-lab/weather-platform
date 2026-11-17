#!/usr/bin/env bash
# Render 빌드 스크립트: 패키지 설치 → 정적 파일 모으기 → DB 만들기 → 시연 데이터 생성.
# 무료 서버는 실행 중에 저장한 파일이 사라지므로, DB·영상은 이 빌드 단계에서 만들어 배포본에 포함시킨다.
set -o errexit

: "${DEMO_PASSWORD:?환경변수 DEMO_PASSWORD(시연 계정 공용 비밀번호)를 설정하세요}"

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py extend_forecasts
