# CLI 사용 설명서 (`keyword_cli.py`)

> Streamlit 서버를 켜지 않고 Windows 터미널·PowerShell·외부 AI 에이전트에서 `my-keyword-tool`의 모든 네이버 키워드 분석 기능을 순수 JSON으로 호출하는 CLI 가이드입니다.

---

## 1. 실행 환경 및 준비

- **프로젝트 경로:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool`
- **Python 실행 파일:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool\.venv\Scripts\python.exe`
- **필수 라이브러리:** `requirements.txt` (`requests`, `pandas`, `python-dotenv`, 표준 `sqlite3`) — **CLI는 `streamlit`을 import하지 않습니다.**
- **인증 정보:** 프로젝트 루트의 `.env` 파일을 자동 로드합니다. (`NAVER_AD_CUSTOMER_ID`, `NAVER_AD_ACCESS_LICENSE`, `NAVER_AD_SECRET_KEY`, `NCP_CLIENT_ID`, `NCP_CLIENT_SECRET`, 선택 `NCP_BLOG_SEARCH_URL`)

### PowerShell 한글 인코딩 권장 설정
CLI 자체적으로 `stdout`/`stderr`/`stdin`을 UTF-8로 강제 설정하지만, PowerShell에서 파이프(`|`)나 리다이렉션(`>`) 시 한글 깨짐을 방지하려면 아래 한 줄을 먼저 실행하는 것을 권장합니다.

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
```

---

## 2. 명령어 한눈에 보기

| 명령어 | 기능 | 소요 API |
|---|---|---|
| `health` | 설정·의존성·DB 접근성 및 선택적 연결 테스트 | 0회 (또는 `--test-connections` 시 3회) |
| `volume` | 다중 키워드 월간 검색량·광고경쟁정도 경량 조회 | 네이버 검색광고 (5개당 1회) |
| `related` | 연관 키워드 및 검색량 수집 | 네이버 검색광고 1회 |
| `autocomplete` | 네이버 자동완성 수집 (기본 / `ㄱ~ㅎ` 초성 확장) | 무료 웹 1회 (확장 시 15회) |
| `batch` | 다중 키워드 경쟁력 일괄 분석 (`volume` / `basic` / `standard`, 50개 초과 자동 분할) | 검색광고 + NCP 블로그 |
| `detail` | 개별 키워드 종합 상세 분석 (블로그·카페 30일·SERP·TOP 10·연관·자동완성·종합등급) | 검색광고 + NCP 블로그 + 무료 웹 |
| `serp` | PC·모바일 통합검색 섹션 배치 독립 분석 | 무료 웹 2회 |
| `trend` | 네이버 데이터랩 검색 트렌드 (최대 5개 키워드) | NCP 데이터랩 1회 |
| `history` | SQLite 영구 조사 기록(`search_history`) 조회 | 0회 (로컬 DB) |
| `help` | 전체 명령어·옵션·종료코드·캐시 TTL을 JSON으로 출력 | 0회 |

> **유료 API 보호 원칙:** 모든 네이버 CLI 명령어는 유료 구글 `DataForSEO` API를 절대 자동 호출하지 않습니다 (`api_usage.paid_apis_called: false`).

---

## 3. 공통 옵션

| 옵션 | 설명 | 예시 |
|---|---|---|
| `--force-refresh` | 로컬 SQLite 캐시(`analysis_cache`)를 무시하고 실시간 재조회 | `--force-refresh` |
| `--max-age <기간>` | 허용할 캐시 최대 경과 시간 (`s`/`m`/`h`/`d` 단위 지원) | `--max-age 30m`, `--max-age 6h`, `--max-age 1800` |
| `--no-save` | `batch`/`detail` 실행 시 `search_history`에 기록을 남기지 않음 | `--no-save` |
| `--output`, `-o <경로>` | 결과 JSON을 UTF-8 파일로 동시 저장 | `-o result.json` |
| `--compact` | 한 줄 JSON + 상세 배점표/긴 목록 축약 출력 (토큰 절약) | `--compact` |

### 기본 캐시 유효기간 (TTL)
- `volume`, `related`, `trend`: **6시간** (`21600초`)
- `autocomplete`, `batch (basic/standard)`: **1시간** (`3600초`)
- `detail`, `serp`: **30분** (`1800초`)
- **오류 결과는 캐시에 저장하지 않습니다.**

---

## 4. 입력 방식 (Windows PowerShell 완벽 지원)

`volume`, `batch`, `trend` 명령어는 아래 입력 방식을 모두 지원합니다.

```powershell
$PY = "C:\Users\TAK\Desktop\MyApps\my-keyword-tool\.venv\Scripts\python.exe"
$CLI = "C:\Users\TAK\Desktop\MyApps\my-keyword-tool\keyword_cli.py"

# 1) 단일 키워드 (공백 포함)
& $PY $CLI detail "신생아 홈캠"

# 2) 쉼표 구분 복수 키워드
& $PY $CLI volume "홈캠,펫캠,신생아 홈캠,무선 홈캠"

# 3) 복수 위치 인자
& $PY $CLI volume "펫캠" "홈캠 SD카드" "와이파이 없는 홈캠"

# 4) UTF-8 텍스트 파일 (줄바꿈/쉼표 혼용 가능)
& $PY $CLI batch --file ".\keywords.txt" --level basic

# 5) JSON 파일 (["a","b"] 또는 {"keywords":["a","b"]})
& $PY $CLI batch --file ".\keywords.json" --level standard --output ".\batch_out.json"

# 6) 표준 입력(stdin)
'["홈캠","펫캠","무선 홈캠"]' | & $PY $CLI volume --stdin
```

---

## 5. 명령어별 상세 사용 예시

```powershell
# 설정 및 실제 API 연결 점검 (비밀번호/키 절대 미노출)
& $PY $CLI health --test-connections

# 1단계: 50~100개 키워드 검색량만 초경량 필터링
& $PY $CLI volume --file ".\candidates.txt" --compact

# 2단계: 후보 20~30개 누적 문서수·누적 포화도 확인 (basic)
& $PY $CLI batch --file ".\shortlist.txt" --level basic --no-save

# 3단계: 후보 10~15개 최근 30일 블로그 발행량 포함 평가 (standard)
& $PY $CLI batch "펫캠,신생아 홈캠,무선 홈캠,홈캠 SD카드" --level standard

# 4단계: 최종 후보 3~5개 정밀 상세 분석 (카페·SERP·상위 TOP 10 URL·요약문 포함)
& $PY $CLI detail "펫캠" --related-limit 20 --output ".\detail_petcam.json"

# 세부 연관 키워드만 수집 (기준어 포함 + 상위 30개)
& $PY $CLI related "홈캠" --only-containing --limit 30

# 네이버 자동완성 ㄱ~ㅎ 초성 확장
& $PY $CLI autocomplete "홈캠" --expand --limit 50

# PC·모바일 통합검색 섹션 배치만 독립 조회
& $PY $CLI serp "펫캠"

# 네이버 데이터랩 트렌드 (최대 5개)
& $PY $CLI trend "펫캠,홈캠" --period 1년 --unit month

# 기존 조사 기록 조회 (최근 30일 / 0이면 전체 영구 기록 / --id로 상세 스냅샷)
& $PY $CLI history --keyword "펫캠" --days 30
& $PY $CLI history --days 0 --mode naver --limit 50
& $PY $CLI history --id 1
```

---

## 6. 출력 채널 분리 및 종료코드 규칙

- **`stdout`:** 오직 RFC-8259 표준 JSON만 출력합니다 (`NaN`/`Infinity` 없음, 일반 로그 절대 혼입 금지).
- **`stderr`:** 치명적 오류 로그 등 진단 메시지만 출력합니다.
- **종료코드 (Exit Code):**

| 종료코드 | JSON `status` | 의미 |
|---:|---|---|
| `0` | `"success"` | 요청한 모든 항목 정상 처리 완료 |
| `2` | `"partial_success"` | 일부 키워드 또는 일부 하위 API(예: SERP/카페) 실패했으나 나머지 결과 반환 |
| `1` | `"error"` | 인자 오류, 인증 키 누락/실패, 전체 분석 실패 (이 경우에도 `stdout`에는 유효한 오류 JSON 반환) |
