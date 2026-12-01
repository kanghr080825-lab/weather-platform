#!/usr/bin/env bash
# Render 빌드 스크립트: 의존성 설치 → 정적 파일 수집 → DB 생성 → 시연 데이터
# (무료 플랜은 디스크가 재배포 때 초기화되므로 배포할 때마다 시연 데이터를 새로 만든다)
set -o errexit

: "${DEMO_PASSWORD:?환경변수 DEMO_PASSWORD(시연 계정 공용 비밀번호)를 Render 에서 설정하세요}"

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_demo
if { [ "${KNOWLEDGE_AI_PROVIDER:-}" = "cloudflare" ] || [ "${KNOWLEDGE_AI_PROVIDER:-}" = "ollama" ]; } \
    && [ "${KNOWLEDGE_RESTORE_REPO_PDFS:-1}" = "1" ]; then
  python manage.py restore_knowledge_pdfs   # PDF 복원은 LLM 서버와 무관하므로 먼저 한다(문서 검색은 항상 된다)
  # 임베딩은 팀원 PC(LLM 서버)에 기대므로, 끝내 실패해도 배포는 계속한다. 끝낸 묶음까지는 저장되어 AI 답변에 쓰이고,
  # 나머지는 기상GPT가 문서 구절로 대신 답한다. 다음 배포 때 다시 시도한다.
  if python manage.py check_knowledge_ai; then
    python manage.py embed_knowledge || echo "⚠ 문서 임베딩을 끝내지 못했습니다(LLM 서버 연결 문제). 배포는 계속합니다."
  else
    echo "⚠ LLM 서버 점검 실패 — 임베딩을 건너뛰고 배포를 계속합니다."
  fi
elif [ "${KNOWLEDGE_AI_SMOKE_TEST:-0}" = "1" ]; then
  python manage.py check_knowledge_ai
fi
