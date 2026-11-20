#!/usr/bin/env bash
# LLM 추론서버 동작 확인. 사용: ./test_llm.sh [서버주소]   (기본 http://localhost:8000)
# 키는 같은 폴더 .env 의 LLM_API_KEY 를 읽는다. 화면에는 출력하지 않는다.
set -euo pipefail
cd "$(dirname "$0")"
set -a; . ./.env; set +a
URL="${1:-http://localhost:${LLM_PORT:-8000}}"

echo "== 1. 모델 목록 ($URL/v1/models)"
curl -sS -m 20 -H "Authorization: Bearer $LLM_API_KEY" "$URL/v1/models"; echo

echo "== 2. 키 없이 접속하면 거부되는지 (401 이 정상)"
curl -sS -m 20 -o /dev/null -w "HTTP %{http_code}\n" "$URL/v1/models"

echo "== 3. 한국어 답변 시험"
curl -sS -m 120 "$URL/v1/chat/completions" \
  -H "Content-Type: application/json" -H "Authorization: Bearer $LLM_API_KEY" \
  -d "{\"model\": \"${LLM_SERVED_NAME:-weather-llm}\", \"temperature\": 0.1, \"messages\": [
        {\"role\": \"system\", \"content\": \"당신은 군 작전기상 지원 AI입니다. [근거]의 정보만 사용하고 한국어로 간결하게 답하십시오.\"},
        {\"role\": \"user\", \"content\": \"[질문] 오늘 오후 비행 가능한가?\\n[근거]\\n[1] 오산기지 15시 시정 8000m, 운고 3000ft, 풍속 12kt\"}]}"
echo
