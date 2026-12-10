# 개발 결과 보고서 (`DEVELOPMENT_REPORT.md`)

- **작성일:** 2026-12-10
- **버전:** `v2.1.0` (`schema_version: "1.0"`, `scoring_version: "2.1"`)
- **대상 프로젝트:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool`

---

## 1. 기존 문제점 분석 및 해결 현황

| # | 문제점 | 원인 | 해결 내용 |
|---|---|---|---|
| 1 | 상세 분석에서 미확인 검색량을 `0`으로 처리 | `exact_df.empty`일 때 `총검색량=0`을 그대로 `evaluate_keyword_opportunity()`에 전달 | 표준 상태(`ok`/`estimated`/`not_found`/`api_error`/`not_requested`) 도입, 미확인 시 `null` 처리 및 포화도·등급 판정 보류(`PENDING`, `score=None`), 실제 `0`은 `ok`로 보존 |
| 2 | 숫자 파싱 실패·대소문자 불일치·후속 청크 누락 | `_parse_count()`가 변환 실패 시 `0` 반환, 대소문자 구분 매칭, `not_found` 미갱신 | `_parse_count_with_status()`로 파싱 실패 시 `None + api_error`, 소문자 정규화 매칭, 후속 청크 발견 시 자동 갱신, 401/403 재시도 금지 / 429·5xx 제한적 재시도 |
| 3 | 30일 발행량 > 누적 문서수 불일치 미감지 | `와이파이 없는 홈캠`처럼 단기 표본 역산치 또는 색인 범위 차이로 30일 발행량이 누적 문서수를 초과해도 경고 없음 | `validate_keyword_data_quality()`로 원본 수치는 훼손하지 않고 `VOLUME_EXCEEDS_TOTAL_DOCS`, `LOW_ESTIMATION_RELIABILITY`, `MISSING_SEARCH_VOLUME`, `API_PARTIAL_FAILURE`, `INCONSISTENT_SOURCE_SCOPE` 경고 반환 |
| 4 | 간이등급 vs 종합등급 혼동 | 연관·일괄(`grade_keyword_row`)과 상세(`evaluate_keyword_opportunity`)가 같은 이름(`추천등급`)으로 노출됨 | `type` (`"preliminary"` vs `"comprehensive"`), `scoring_version`, `used_metrics`, `missing_metrics`를 결과에 명시하고 UI 테이블을 `간이등급`으로 구분 |
| 5 | 40~50개 일괄 분석 시 리포트 30개 잘림 | `report_formatter.py` 및 `app.py`의 `max_rows=30` / `15` | `max_rows=None` 기본값으로 전량 출력 + 일괄 분석 JSON 전체 복사 모드 추가 + CLI 전량 JSON 반환 |
| 6 | Windows SQLite 파일 잠금 누수 | `with sqlite3.connect(...) as conn:`이 연결을 `close()`하지 않음 | `_db_conn()` 컨텍스트 매니저로 명시적 `conn.close()` 적용 (단위 테스트에서 발견·즉시 수정) |

---

## 2. 수정 및 신규 추가 파일 목록

### 수정된 기존 파일
- [services/naver_ad.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_ad.py) — 엄격한 숫자 파싱, 5종 상태 코드, 후속 청크 갱신, 인증/한도 재시도 분리, `get_keyword_volumes_with_meta()`
- [services/naver_blog_activity.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_blog_activity.py) — `top_items`에 원문 `url`·`summary(description)`·`api_calls` 포함
- [services/naver_cafe_activity.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_cafe_activity.py) — `top_items`에 원문 `url`·`summary(dsc_link)` 포함
- [services/naver_batch.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_batch.py) — `검색량상태`, `발행량신뢰도`, `간이등급`, `None` 보존, 1회 재시도
- [services/keyword_scoring.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/keyword_scoring.py) — `SCORING_VERSION="2.1"`, `validate_keyword_data_quality()`, `evaluate_preliminary_keyword()`, 상세 분석 미확인 보류 및 구조화 메타데이터
- [services/history_store.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/history_store.py) — `analysis_cache` 테이블 분리 추가(기존 `search_history` 무손실 보존), `_db_conn()` 명시적 close
- [services/report_formatter.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/report_formatter.py) — `max_rows=None` 전량 출력, 간이/최종 등급 및 미확인 안내 강화
- [app.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py) — 미확인 검색량 상세 판정 보류·포화도 보류, 데이터 품질 경고 표시, 일괄 JSON 전체 복사, `services.keyword_analysis` 핫리로드 등록

### 신규 추가 파일
- [services/keyword_analysis.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/keyword_analysis.py) — Streamlit 비의존 공통 분석 서비스 (9개 핵심 실행 함수)
- [keyword_cli.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/keyword_cli.py) — AI 전용 CLI 진입점 (10개 명령어, 순수 JSON `stdout`, 종료코드 `0`/`2`/`1`)
- [tests/test_data_validation.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/tests/test_data_validation.py) — 데이터 파싱·품질경고·재시도·NaN 정화 단위 테스트 (7개)
- [tests/test_keyword_analysis.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/tests/test_keyword_analysis.py) — 공통 서비스·캐시·50개 초과 분할·비밀키 미노출 테스트 (5개)
- [tests/test_keyword_cli.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/tests/test_keyword_cli.py) — CLI 서브프로세스·입력 형식·종료코드·Streamlit 미로드 테스트 (7개)
- `docs/CLI_USAGE.md`, `docs/AI_INTERFACE.md`, `docs/JSON_SCHEMA.md`, `docs/response.schema.json`, `docs/CHANGELOG.md`, `docs/DEVELOPMENT_REPORT.md`

---

## 3. 기존 아키텍처 존중 및 조정 사항

- **공통 서비스 계층 (`services/keyword_analysis.py`):** 기존 UI(`app.py`)를 대규모 리팩터링하지 않고도 UI와 CLI가 동일한 `services/naver_*` 수집기 및 `services/keyword_scoring.py` 평가 함수를 그대로 공유하도록 설계해 기존 화면 안정성을 100% 유지했습니다.
- **SQLite 캐시 테이블 분리:** 기존 `data/keyword_history.db`의 `search_history` 스키마를 변경하지 않고 같은 DB 파일 안에 `analysis_cache` 테이블만 `CREATE TABLE IF NOT EXISTS`로 추가해 기존 사용자 조사 기록을 단 1건도 손상시키지 않았습니다.

---

## 4. 실행한 테스트 및 검증 결과

### 4.1 문법·스키마·자동화 단위 테스트 (`py_compile` & `unittest`)
- 문법 검사: 핵심 모듈 8개(`app.py`, `keyword_cli.py`, `services/naver_ad.py`, `services/naver_blog_activity.py`, `services/naver_cafe_activity.py`, `services/keyword_scoring.py`, `services/history_store.py`, `services/keyword_analysis.py`) `py_compile` 8/8 통과
- 실행 명령: `.venv\Scripts\python.exe -m unittest discover -s tests -v`
- 최종 실행 결과 (최종 수정 반영 후 재검증): **19 / 19 전체 통과 (8.21초)** — `test_data_validation` (7건), `test_keyword_analysis` (5건), `test_keyword_cli` (7건)
- 추가 정합성 검증: `volume` 명령어 `data_quality.missing_fields == []` 확인, `docs/response.schema.json` JSON 파싱 및 최상위 10개 속성 유효성 통과
- 검증 항목: Streamlit 미import 확인, 정상/실제 0/`< 10`/미확인/파싱오류/후속청크 발견, 401 재시도 차단, 429 재시도, `VOLUME_EXCEEDS_TOTAL_DOCS` 및 `LOW_ESTIMATION_RELIABILITY`, 55개 키워드 자동 분할, 캐시 히트/강제갱신/오류 비캐싱, 비밀키 미노출, 한글/공백/파일/JSON/stdin 입력, 종료코드 `0`/`1`.

### 4.2 실제 네이버 API 라이브 테스트 (2026-12-10 실행, 유료 구글 API 호출 0회)
- `health --test-connections`: `rc=0`, `naver_ready=True` (네이버 검색광고 OK, NCP 블로그 OK, 선택 NCP 카페글 OFF 정상 감지)
- `volume` (7개 지정 키워드): 1차 2회 호출 → **2차 7/7 캐시 히트(API 호출 0회)**

| 키워드 | PC | 모바일 | 총검색량 | 상태 | 광고경쟁 | 누적문서수 | 30일 블로그 | batch 간이등급 | 경고 |
|---|---:|---:|---:|---|---|---:|---:|---|---|
| 홈캠 | 11,600 | 40,000 | 51,600 | `ok` | `high` | 129,091 | 8,573 (`extrapolated`) | `B-` (49) | - |
| 펫캠 | 430 | 1,520 | 1,950 | `ok` | `high` | 17,142 | 853 (`binary_exact`) | `B+` (61) | - |
| 신생아 홈캠 | 250 | 980 | 1,230 | `ok` | `medium` | 15,946 | 863 (`binary_exact`) | `B-` (53) | - |
| 무선 홈캠 | 190 | 1,000 | 1,190 | `ok` | `medium` | 12,510 | 891 (`binary_exact`) | `B-` (53) | - |
| 홈캠 SD카드 | 190 | 1,030 | 1,220 | `ok` | `medium` | 13,176 | 1,053 (`extrapolated`) | `B-` (53) | - |
| 충전식 홈캠 | 10 | 80 | 90 | `ok` | `high` | 2,753 | 166 (`binary_exact`) | `D+` (23) | - |
| 와이파이 없는 홈캠 | 20 | 310 | 330 | `ok` | `medium` | 3,579,868 | 60,083 (`capped_high`) | `D+` (22) | `LOW_ESTIMATION_RELIABILITY` |

- `detail "펫캠"`: `tot=1,950`, `docs=17,142`, `b30=853`, `c30=128`, `mo_rank=6`, **최종 종합등급 `C (38점)`**, 상위 블로그 10건(URL+요약문 포함), 상위 카페 10건, 경고 `['INCONSISTENT_SOURCE_SCOPE']`
- `related "홈캠" --limit 10 --only-containing`: 전체 `1,200` → 포함 필터 `52` → 반환 `10` (`truncated: true`)
- `autocomplete "홈캠"`: 10건 정상 반환
- `serp "펫캠"`: `pc_first=7`, `mo_first=6`
- `trend "펫캠,홈캠" --period 3개월 --unit month`: `rc=0`, 정상 시계열 반환

### 4.3 기존 UI vs 신규 CLI 결과 일치 검증 (`펫캠`, 동일 시점 실행)
| 항목 | UI 결과 | CLI 결과 | 일치 여부 |
|---|---:|---:|:---:|
| 월간 총 검색량 | `1,950` | `1,950` | ✅ 일치 |
| 블로그 누적 문서수 | `17,142` | `17,142` | ✅ 일치 |
| 최근 30일 블로그 발행량 | `853` | `853` | ✅ 일치 |
| 최근 30일 카페 발행량 | `128` | `128` | ✅ 일치 |
| 모바일 블로그 첫 노출 순위 | `6번째` | `6번째` | ✅ 일치 |
| 최종 종합등급 / 점수 | `C` / `38점` | `C` / `38점` | ✅ 일치 |

### 4.4 기존 Streamlit 회귀 테스트
- `AppTest.from_file("app.py")` 실행 완료: 4개 탭(`네이버 키워드 분석`, `다중 키워드 일괄 분석`, `구글 키워드 분석 · 비교`, `조사 기록 · 로그`) 정상 렌더링, 예외 0건.

---

## 5. 미검증 사항 · 알려진 한계 · 추후 개선

- **미검증 사항:**
  - 구글 유료 `DataForSEO` 라이브 호출은 잔액 보호 원칙에 따라 이번 테스트에서 호출하지 않았습니다 (기존 구글 탭 코드는 무변경 유지).
  - 실제 브라우저 수동 클릭(UI) 및 Streamlit Community Cloud 원격 재배포, 포터블 ZIP 재빌드는 이번 CLI 버전업 완료 후 사용자 확인 시 실행할 예정입니다.
  - NCP 콘솔의 선택 기능인 `검색 > 카페글` API는 현재 계정에 비활성화 상태여서 `cafe_total`은 `null`로 반환됩니다.
- **알려진 한계:**
  - 네이버 웹 카페 검색은 스팸/중고거래 대량 매물을 자체 필터링하므로 블랙키위 내부 DB 집계와 수치 차이가 발생할 수 있으며, 이를 `INCONSISTENT_SOURCE_SCOPE` 경고로 투명하게 안내합니다.
- **추후 확장(P2) 제안:**
  - `services/keyword_analysis.py` 위에 얇은 로컬 MCP 서버(`mcp_server.py`) 또는 FastAPI 서버(`api_server.py`) 래퍼 추가
  - 구글 분석 CLI 명령(`google-detail` — 명시적 `--allow-paid` 플래그 가드 포함) 확장
