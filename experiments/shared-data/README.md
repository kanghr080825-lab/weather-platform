<!-- BEGIN: jeraldinekr-max | private shared weather archive setup -->
# 공유 기상자료 저장소 — R2 연결 준비

## 현재 상태 (2026-11-19)
- 테스트 브랜치 codex/historical-download-test-20261119에만 새 파일 추가. 기존 코드/main 변경 및 병합 없음.
- 낙뢰 1개, ASOS 2개, 레윈존데 1개, 천리안2A NetCDF 2개: 총 6개 / 2,127,212 bytes 준비.
- 실제 수신 파일과 준비 파일의 바이트/해시 일치, 재업로드 중복 방지, 다른 내용 덮어쓰기 거부, 변조 거부 등 5개 테스트 통과.
- **Cloudflare 버킷 생성 및 실제 업로드 미완료.** 연결된 계정 및 아래 3개 Secret이 없음. 모의 저장소 테스트만 수행했으며 실제 R2 API 동작은 미검증.
- [실행 및 검사 결과](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44452661440)
- [공유용 파일 묶음·catalog.json·연결 상태(30일 보관)](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44452661440/artifacts/14496327085)
이 임시 묶음은 저장소 접근 권한이 있는 사람이 다운로드 가능하며, R2 영구 공유 공간을 대체하지 않는다.

## 계정에서 한 번 설정
1. [Cloudflare 대시보드](https://dash.cloudflare.com/)에서 R2를 활성화하고 비공개 버킷 weather-platform-data를 만든다. public development URL 및 public custom domain은 활성화하지 않는다.
2. R2 API 토큰을 생성한다. Object Read & Write, 해당 버킷만 허용한다. 생성된 S3 Access Key ID와 Secret Access Key를 사용한다(일반 Cloudflare API 토큰 문자열과 다름).
3. [GitHub Actions Secrets](https://github.com/kanghr080825-lab/weather-platform/settings/secrets/actions)에 다음 이름으로 등록한다.
   - R2_ACCOUNT_ID: 32자리 Cloudflare account ID
   - R2_ACCESS_KEY_ID: S3 access key ID
   - R2_SECRET_ACCESS_KEY: S3 secret access key
4. 버킷 이름이 다르면 Repository Actions Variable R2_BUCKET_NAME을 지정한다. 기본 weather-platform-data.
5. 위 실행의 Re-run failed jobs를 실행하면 준비된 코드를 다시 실행하고 업로드한다.
6. upload-report.json에서 uploaded 상태 및 catalog_key를 확인해야 연결 완료로 본다.

비밀값은 채팅/코드/보고서에 기록하지 않는다. 저장소 소유자가 Secrets를 직접 등록해야 한다.
R2 활성화에 결제수단/요금제 확인이 필요할 수 있으며 현재 계정에서 가입·결제 작업은 수행하지 않았다.

## 저장 방식
- raw/{자료종류}/{YYYY}/{MM}/{DD}/{sha256}/{파일명}
- catalog/snapshots/{목록내용의sha256}.json
- 원본 수입 파일을 변환 없이 저장한다. 텍스트는 앞선 수집 단계에서 이미 UTF-8로 변환된 보존본이므로 catalog의 representation에 명시했다. 기상청 원시 응답 바이트와 동일하다고 주장하지 않는다.
- SHA256 기반 경로와 PutObject If-None-Match:* 조건으로 기존 파일 덮어쓰기를 막는다.
- 기존 경로가 있으면 실제 바이트를 다시 비교한다. 충돌하면 실패한다.
- 같은 관측시각의 정정본이 내용이 다르면 다른 해시 경로로 남는다.
- catalog 스냅샷에는 관측기간/지점/파일 크기/해시/수집 실행 출처/표현 형식을 기록한다. 원래 정확한 수신시각은 출처 실행을 참조한다.
- 이는 프로그램의 덮어쓰기 방지이며 Object Lock/WORM 설정이 아니다. 관리자 또는 다른 쓰기 토큰의 변경까지 막는 보장은 없다.

## 사용하는 사람
일반 사용자는 버킷을 공개하지 않고 읽기 전용 R2 토큰 또는 제한시간 다운로드 링크를 사용한다.
별도 발급한 읽기 전용 토큰을 같은 R2 환경변수 이름으로 설정해 아래 조회 명령을 사용할 수 있다.
업로드 토큰을 일반 사용자에게 배포하지 않는다.

```bash
python -m pip install "boto3>=1.40,<2"
python experiments/shared-data/shared_data.py list-catalogs
python experiments/shared-data/shared_data.py download-link --key "raw/자료경로" --seconds 900
```

임시 URL은 접근 권한을 가진 링크이므로 필요한 대상에게만 전달한다. 현재 플랫폼의 로그인·검색 UI 연결은 아직 구현하지 않았다. 기존 코드를 건드리지 않는 별도 수입/조회 도구다.

## 보관 기간과 복구
처음 수집 아티팩트는 7일 보관이므로 자동 수입 워크플로는 그 기간 안에 재실행해야 한다.
그 이후에는 위 30일 공유 묶음을 내려받아 압축 해제한 디렉터리를 직접 업로드할 수 있다.

```bash
python experiments/shared-data/shared_data.py upload --root "/압축해제한/shared-weather-archive-staging"
```

실제 R2로 옮기기 전까지는 아티팩트 만료를 고려해야 한다. 자동 재수집 또는 영구 보관 완료로 간주하지 않는다.
외부 공개 재배포 조건은 검토하지 않았으므로 일단 비공개 팀 공유만 대상으로 한다.

공식 문서: [R2 S3 연결](https://developers.cloudflare.com/r2/get-started/s3/), [조건부 쓰기](https://developers.cloudflare.com/r2/api/s3/conditional-operations/), [임시 다운로드 URL](https://developers.cloudflare.com/r2/api/s3/presigned-urls/).
<!-- END: jeraldinekr-max | private shared weather archive setup -->
