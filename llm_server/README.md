# AI 기상비서 LLM 추론서버 (KISTI GPU)

KISTI GPU 노드 1대(A100 80GB × 2)에 vLLM 으로 오픈 모델을 띄우고, 플랫폼의 AI 기상비서를 연결한다.
인터넷 기반 시험용 구성이다. **실제 업무 자료는 넣지 않는다.**

- 기본 모델: `Qwen/Qwen3-30B-A3B-Instruct-2507` (Apache 2.0, 한국어 가능, 사고 과정 없이 바로 답하는 Instruct 판)
- API: OpenAI 호환 `/v1/chat/completions`, `--api-key` 로 보호

## 1. 서버에 설치 (KISTI 노드 터미널, 컨테이너 밖)

GraphCast 학습·추론이 돌고 있지 않은 노드를 고른다 (`nvidia-smi` 로 GPU 사용 확인). GPU 를 함께 쓰면 메모리 부족으로 둘 다 멈춘다.

```bash
mkdir -p /root/graphcast/llm/hf_cache
cd /root/graphcast/llm            # 이 폴더(llm_server/)의 파일 3개를 여기로 복사
cp .env.example .env
openssl rand -hex 24              # 나온 값을 .env 의 LLM_API_KEY= 뒤에 붙여 넣는다
vi .env

docker compose up -d              # 첫 실행은 모델(약 60GB) 다운로드로 수십 분 걸린다
docker logs -f weather-llm        # "Application startup complete" 가 나오면 준비 완료 (Ctrl+C 로 보기 종료)
```

## 2. 동작 확인

```bash
chmod +x test_llm.sh
./test_llm.sh                                 # 서버 안에서
./test_llm.sh http://<노드 공인 IP>:8000      # 바깥에서 접속되는지 (플랫폼 PC 나 Render 에서 쓰려면 필요)
```

- 1번에 `weather-llm` 모델이 보이고, 2번이 `HTTP 401`, 3번에 한국어 답변이 나오면 정상이다.
- 바깥에서 접속이 안 되면 KISTI 에 해당 노드의 **8000 포트 인바운드 허용**을 요청한다. 접속 키 없이는 거부되지만, 가능하면 플랫폼 서버 IP 만 허용하도록 요청한다.

## 3. 플랫폼 연결

| 환경변수 | 값 |
|---|---|
| `LLM_BACKEND` | `openai_compatible` |
| `LLM_ENDPOINT` | `http://<노드 공인 IP>:8000` |
| `LLM_MODEL` | `weather-llm` |
| `LLM_API_KEY` | 서버 `.env` 의 키 |
| `LLM_TIMEOUT` | `60` |

- 이 PC: PowerShell 에서 `$env:LLM_BACKEND = "openai_compatible"` 처럼 넣은 뒤 서버를 실행한다.
- Render: 서비스 화면 **Environment** 에 위 값을 넣고 **Manual Deploy**. 키는 저장소에 적지 않는다.

연결되면 AI 기상비서 답변의 처리 과정에 `openai_compatible` 로 표시된다. LLM 이 실패하거나 근거에 없는 숫자를 쓰면 자동으로 정형(템플릿) 답변으로 돌아간다.

## 운영 명령

```bash
docker compose stop      # GPU 를 GraphCast 에 돌려줄 때
docker compose start
docker compose down      # 컨테이너 삭제 (받은 모델은 hf_cache 에 남는다)
```

모델을 바꾸려면 `.env` 의 `LLM_MODEL` 만 고치고 `docker compose up -d` 를 다시 실행한다.
