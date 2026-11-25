#!/usr/bin/env bash
# Render 빌드 스크립트: 의존성 설치 → 정적 파일 수집 → DB 생성 → 시연 데이터
# (무료 플랜은 디스크가 재배포 때 초기화되므로 배포할 때마다 시연 데이터를 새로 만든다)
set -o errexit

: "${DEMO_PASSWORD:?환경변수 DEMO_PASSWORD(시연 계정 공용 비밀번호)를 Render 에서 설정하세요}"

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_demo
if [ "${KNOWLEDGE_AI_PROVIDER:-}" = "cloudflare" ] && [ "${KNOWLEDGE_RESTORE_REPO_PDFS:-1}" = "1" ]; then
  python manage.py check_knowledge_ai
  if [ "${DEMO_AUTO_LOGIN:-1}" = "0" ]; then
    python manage.py restore_knowledge_pdfs
    python manage.py embed_knowledge
  else
    echo "Knowledge PDFs require explicit login. Skipping import in demo auto-login mode."
  fi
elif [ "${KNOWLEDGE_AI_SMOKE_TEST:-0}" = "1" ]; then
  python manage.py check_knowledge_ai
fi
