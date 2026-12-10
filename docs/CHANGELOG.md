# 변경 이력 (`CHANGELOG.md`)

## v2.1.0 (2026-12-10) — AI 연동 CLI 인터페이스 & 데이터 신뢰성 강화

### 신규 추가
- **`keyword_cli.py`**: Streamlit 없이 독립 실행되는 AI 전용 CLI 추가 (`volume`, `related`, `autocomplete`, `batch`, `detail`, `serp`, `trend`, `history`, `health`, `help`). `stdout` 순수 JSON / `stderr` 로그 분리, 종료코드 `0`/`2`/`1`, Windows PowerShell UTF-8 및 `--file`/`--stdin`/`--output`/`--compact` 지원.
- **`services/keyword_analysis.py`**: UI에 종속되지 않는 공통 분석 서비스 계층 신설 (캐시 관리, API 호출량 추적, 유료 DataForSEO 자동 차단, JSON NaN/Inf 정화, 50개 초과 키워드 자동 분할).
- **`analysis_cache` 테이블 (`services/history_store.py`)**: 영구 조사 기록(`search_history`)과 TTL 캐시(`analysis_cache`) 역할 분리, `--force-refresh`/`--max-age` 지원, 오류 결과 캐싱 방지, Windows SQLite 파일 잠금 방지(`_db_conn` 명시적 close).
- **데이터 품질 검증 (`validate_keyword_data_quality`)**: `VOLUME_EXCEEDS_TOTAL_DOCS`, `LOW_ESTIMATION_RELIABILITY`, `MISSING_SEARCH_VOLUME`, `API_PARTIAL_FAILURE`, `INCONSISTENT_SOURCE_SCOPE`, `NEGATIVE_METRIC_VALUE` 경고 코드 체계 도입.
- **자동화 테스트 스위트 (`tests/`)**: `test_data_validation.py`, `test_keyword_analysis.py`, `test_keyword_cli.py` (19개 테스트 케이스).
- **연동 문서 (`docs/`)**: `CLI_USAGE.md`, `AI_INTERFACE.md`, `JSON_SCHEMA.md`, `response.schema.json`, `DEVELOPMENT_REPORT.md`, `CHANGELOG.md`.

### 개선 및 버그 수정
- **`services/naver_ad.py`**: 숫자 파싱 실패를 `0`으로 치환하던 로직을 `None + api_error`로 수정, 실제 `0`은 `ok`로 보존, 후속 청크에서 뒤늦게 발견된 키워드의 `not_found` 자동 갱신, 401/403 인증 오류 재시도 금지 및 429/5xx 제한적 재시도 적용, 대소문자 무시 정규화 매칭.
- **`services/naver_blog_activity.py` / `naver_cafe_activity.py`**: 상위 게시글 JSON(`top_items`)에 실제 원문 `url`과 요약문(`summary`) 포함.
- **`services/keyword_scoring.py`**: 평가 버전(`SCORING_VERSION="2.1"`), 간이(`preliminary`) vs 종합(`comprehensive`) 메타데이터 명시, 미확인 검색량 시 포화도·등급 판정 보류(`PENDING`, `score=None`).
- **`services/report_formatter.py`**: 마크다운 리포트 `max_rows=30`/`15` 잘림 해제(`max_rows=None`).
- **`app.py`**: 상세 분석 화면에도 미확인 검색량 판정 보류 및 데이터 품질 경고 배너 동기화, 일괄 분석 전체 JSON 복사 모드 추가.
