# 문서 검색 AI 배포

Render 서비스에 `KNOWLEDGE_AI_PROVIDER=cloudflare`, `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_API_TOKEN`을 등록합니다. 비밀 토큰은 Render 환경 변수로 입력합니다.
`KNOWLEDGE_AI_SMOKE_TEST=1`로 배포하면 빌드 로그에서 공개 예제의 임베딩과
답변 호출 결과를 확인할 수 있습니다.

운영 DB와 문서 파일 저장소가 준비되면 해당 환경에서 다음 명령을 실행합니다.

```sh
python manage.py import_knowledge_pdfs /path/to/document.pdf --published YYYY-MM-DD --classification 1
python manage.py embed_knowledge
```

`KNOWLEDGE_CLOUDFLARE_DOCUMENT_IDS`에는 해당 DB에서 Cloudflare 전송을 승인한
문서 ID를 쉼표로 구분해 넣습니다. 빈 목록이면 Workers AI에 문서가 전달되지
않습니다. 답변을 요청한 사용자가 열람할 수 있는 자료만 근거로 사용합니다.
문서를 변경하거나 재색인하면 `embed_knowledge`를 다시 실행합니다.

Render 무료 서비스에서는 재시작과 배포 시 변경된 로컬 파일이 사라집니다.
PDF와 벡터를 유지하려면 영구 저장소를 연결하거나 비공개 원본에서 복원하는
빌드 절차를 구성해야 합니다.
