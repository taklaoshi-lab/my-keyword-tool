# 나만의 키워드 분석기 (`my-keyword-tool`) 프로그램 구조 및 코드 분석서

> **목적:** 본 문서는 `my-keyword-tool`의 전체 아키텍처, 파일·모듈별 역할, 핵심 함수 인덱스, 외부 API 연동, 등급 계산 로직, SQLite DB 스키마, 그리고 **재사용·확장(자동화·웹 API·AI 파이프라인 등) 가이드**를 한눈에 파악할 수 있도록 정리한 기술 레퍼런스입니다.

---

## 1. 한눈에 보는 전체 아키텍처

이 프로젝트는 **UI 계층(`app.py`)과 비즈니스 로직/API 계층(`services/*.py`)이 완전히 분리**되어 있습니다.  
즉, **`services/` 폴더의 14개 모듈은 Streamlit 없이 일반 파이썬 스크립트·FastAPI 서버·자동화 봇·엑셀 파이프라인에서도 그대로 `import`해서 재사용**할 수 있습니다.

```mermaid
flowchart LR
    subgraph Entry["실행 및 배포 계층"]
        L["launcher.pyw (Windows 무창 실행)"]
        BP["build_portable.py (포터블 ZIP 빌더)"]
        UM["update_mobile.py (GitHub/Cloud 배포)"]
    end

    subgraph UI["프레젠테이션 계층 (Streamlit 1.67+)"]
        APP["app.py (3,272줄 · 4개 탭 · 캐시 · 상태관리)"]
        CFG[".streamlit/config.toml (라이트/다크 테마)"]
    end

    subgraph Core["비즈니스 로직 계층 (services/ · UI 독립)"]
        NA["naver_ad.py (검색광고 검색량)"]
        NH["naver_hub.py (NCP 블로그·카페 문서수)"]
        NB["naver_blog_activity.py (30일 발행량·최신성)"]
        NC["naver_cafe_activity.py (30일 카페·TOP10)"]
        NS["naver_serp.py (PC/MO 섹션 배치 파서)"]
        ND["naver_datalab.py (트렌드·쇼핑인사이트)"]
        NAC["naver_autocomplete.py (네이버 자동완성)"]
        NBA["naver_batch.py (다중 일괄 분석)"]
        GA["google_autocomplete.py (구글 자동완성·도메인 분류)"]
        GD["google_dataforseo.py (구글 검색량·CPC·SERP)"]
        GS["google_serper.py (무료 구글 SERP)"]
        SC["keyword_scoring.py (15단계 S+~D- 등급 엔진)"]
        RF["report_formatter.py (AI 복사용 마크다운 생성)"]
        HS["history_store.py (SQLite 영구 기록 DB)"]
    end

    subgraph Storage["로컬 저장소 및 설정"]
        ENV[".env / st.secrets (API 키 · 비밀번호)"]
        DB["data/keyword_history.db (SQLite 영구 DB)"]
    end

    L --> APP
    CFG --> APP
    APP --> Core
    APP --> ENV
    HS --> DB
    NBA --> NA
    NBA --> NH
    NBA --> NB
    NBA --> SC
    GD --> GA
    GS --> GA
    NC --> NH
```

---

## 2. 디렉터리 및 파일 전체 맵

| 경로 | 줄 수 | 역할 | 비고 |
|---|---:|---|---|
| [app.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py) | 3,272 | 메인 Streamlit 대시보드 (4개 탭 · 사이드바 · 캐시 · 복원) | 핵심 UI 엔트리포인트 |
| [launcher.pyw](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/launcher.pyw) | 71 | Windows 백그라운드 실행기 (콘솔창 없음, 중복실행 방지) | `.venv` / 포터블 `python_runtime` 자동 감지 |
| [build_portable.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/build_portable.py) | 228 | Windows 임베디드 Python 포터블 ZIP 생성기 | 개인 `.env`/DB 포함 자동 차단 |
| [update_mobile.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/update_mobile.py) | 95 | GitHub 자동 커밋·리베이스·푸시 (Streamlit Cloud 반영) | `모바일_업데이트.bat`에서 호출 |
| [.streamlit/config.toml](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/.streamlit/config.toml) | 127 | Noto Sans KR 듀얼(라이트/다크) 고밀도 대시보드 테마 | 에메랄드 포인트 (`#059669`) |
| [requirements.txt](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/requirements.txt) | 4 | 의존성 4개 (`streamlit>=1.57.0`, `requests`, `pandas`, `python-dotenv`) | 경량 의존성 구조 |
| [API_키_5분_발급가이드.html](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/API_키_5분_발급가이드.html) | - | 배포용 오프라인 HTML 안내서 | 포터블 ZIP에 자동 동봉 |
| [DEPLOY_MOBILE.md](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/DEPLOY_MOBILE.md) | 95 | Streamlit Community Cloud 무료 모바일 배포 매뉴얼 | GitHub Private 연동 |
| `data/keyword_history.db` | - | SQLite 영구 조사 기록 DB (자동 생성, Git 제외) | 전체 결과 스냅샷 저장 |
| `release/MyKeywordTool_Portable.zip` | - | 빌드된 포터블 PC 배포 ZIP (약 98MB, Git 제외) | `포터블_배포판_만들기.bat`으로 재생성 |

---

## 3. `app.py` 내부 구조 (3,272줄 섹션 가이드)

코드를 직접 수정하거나 기능을 떼어낼 때 아래 라인 번호를 바로 참고하세요.

| 구간 | 라인 | 핵심 기능 |
|---|---|---|
| **핫리로드 모듈 동기화** | [app.py#L1-L108](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L1-L108) | `_sync_service_modules()`: `services/*.py` 수정 시 파일 mtime을 감지해 의존 순서대로 자동 `importlib.reload` |
| **설정 · 비밀번호 잠금** | [app.py#L120-L186](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L120-L186) | `_get_config()` (`st.secrets` 우선 → `.env` 폴백), `_is_cloud_env()`, `APP_PASSWORD` 잠금 화면, `st.session_state` 초기화 |
| **캐시 래퍼 (12개)** | [app.py#L189-L333](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L189-L333) | 네이버 계열 `@st.cache_data(ttl="10m")`, 구글 DataForSEO/Serper 계열 `@st.cache_data(ttl="1h")` (유료 크레딧 중복 과금 방지) |
| **사이드바 (API 키 · 테스트)** | [app.py#L342-L613](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L342-L613) | 네이버/구글 키 입력·`.env` 저장, PC 전용 **모바일 Secrets 원클릭 복사**, 4종 연결 테스트(블로그·카페·DataForSEO·Serper), 종료 버튼 |
| **재사용 Fragment 컴포넌트** | [app.py#L616-L1566](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L616-L1566) | `render_ai_copy_section`, `render_blog_cafe_comparison_card`, `render_top_blogs_section`, `render_serp_section`, `render_search_trend_section`, `render_shopping_insight_section`, `render_autocomplete_section`, `render_batch_results_section`, `render_google_autocomplete_section` |
| **탭 1: 네이버 키워드 분석** | [app.py#L1581-L2101](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L1581-L2101) | 검색 폼(세부 키워드 우선 토글), 자동 영구 저장, 복원 스냅샷 표시, 15단계 등급 배너, 4x2 KPI, 블로그·카페 2단 비교, SERP/트렌드/쇼핑/자동완성/연관 3종 뷰 |
| **탭 2: 다중 키워드 일괄 분석** | [app.py#L2102-L2195](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L2102-L2195) | 최대 50개 일괄 비교, 30일 발행량 옵션, 정렬·CSV·AI 리포트, 최대 5개 트렌드 비교 |
| **탭 3: 구글 키워드 분석 · 비교** | [app.py#L2196-L2709](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L2196-L2709) | 하이브리드(자동완성 무료 + Serper 무료 SERP + DataForSEO 검색량/CPC/AI 개요), 15단계 애드센스 판정, 네이버 동시 비교, 12개월 추이 |
| **탭 4: 조사 기록 · 로그** | [app.py#L2710-L3272](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/app.py#L2710-L3272) | 기간/채널/키워드 필터, 클릭 즉시 전체 대시보드 상세 렌더링, 동일 키워드 시계열 변화 비교, 원래 탭 복원(API 비용 0원), JSON 백업/병합 |

### `st.session_state` 상태 키 요약
- `authenticated`: `APP_PASSWORD` 인증 통과 여부
- `naver_analysis`: 현재 표시 중인 네이버 분석 결과 dict (`keyword`, `clean_input`, `main_row`, `target_df`, `all_related_df`, `history_saved`, 복원 시 `restored_*`)
- `recent_analyses`: 현재 세션 내 최근 분석 키워드 즉시 전환 캐시 dict
- `shopping_insight_result`, `autocomplete_volumes`: 탭 1 하단 인터랙션 결과
- `batch_analysis`, `batch_trend_df`: 탭 2 일괄 분석 결과 및 트렌드 비교 결과
- `google_analysis`: 탭 3 구글 분석 결과 dict (`keyword`, `metrics`, `related_df`, `serp`, `naver_cmp`, `errors`, `restored_at`)

---

## 4. `services/` 모듈별 상세 코드 맵 (14개)

### A. 네이버 수집 · 분석 모듈 (8개)

1. **[naver_ad.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_ad.py)** (156줄) — 네이버 검색광고 API (HMAC-SHA256 서명)
   - `get_related_keywords(keyword, ...)`: 연관 키워드 전체 + PC/모바일/총검색량 + 광고 경쟁정도 DataFrame 반환
   - `get_keyword_volumes(keywords, ...)`: 최대 5개씩 배치 요청으로 다수 키워드의 정확한 월간 검색량 조회
   - `_parse_count()`: 네이버 특유의 `"< 10"` 문자열을 `5`로 안전 변환

2. **[naver_hub.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_hub.py)** (234줄) — NCP NAVER API HUB 공식 검색 API
   - `get_blog_doc_count(keyword, ...)`: 블로그 누적 문서수 (`total`) 조회
   - `get_cafe_doc_count(keyword, ...)`: 카페 누적 문서수 (`total`) 조회 (NCP Application에 `카페글` 활성화 시 자동 동작, 미활성화 시 `None`)
   - `test_ncp_connection()`, `test_ncp_cafe_connection()`: 자격증명 형식 검증(10자리 ID / 40자리 Secret) + 한국어 오류 가이드

3. **[naver_blog_activity.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_blog_activity.py)** (334줄) — 최근 30일 블로그 발행량 & 상위 최신성
   - `estimate_30d_blog_volume(keyword, ...)`: `sort=date` 기반 4단계 하이브리드 집계
     - **100건 미만:** 1회 호출로 정확 집계 (`exact`)
     - **100~1,000건:** 2~10페이지 **이진 탐색**(최대 3~4회 추가 호출)으로 정확 집계 (`binary_exact`)
     - **1,000건 초과:** 1,000번째 글의 경과일수로 일평균 역산 (`extrapolated`) + 표본 일수별 신뢰도 라벨(`reliability_label`) 부여
     - **당일 1,000건 초과:** `30,000건+ (초고발행)` (`capped_high`)
   - `analyze_top_blog_freshness(keyword, top_n=10, ...)`: `sort=sim` 상위 10개 블로그의 평균/중앙 경과일, 30일·90일 내 비중 계산

4. **[naver_cafe_activity.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_cafe_activity.py)** (283줄) — 최근 30일 네이버 카페 발행량 & 상위 카페글
   - `analyze_naver_cafe_activity(keyword, ...)`: API 키 없이 네이버 웹 카페 검색(`tab.cafe.all`)의 1개월 최신순(`so:dd,p:1m`) + 정확도순(`so:r,p:1m`) 페이징 파싱
   - `parse_korean_relative_age_days()`: `"방금 전"`, `"4시간 전"`, `"어제"`, `"3주 전"`, `"2026.11.15."` → 경과일(float) 변환
   - NCP 카페 API 활성화 시 `total_docs` 자동 병합

5. **[naver_serp.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_serp.py)** (404줄) — PC · 모바일 통합검색 섹션 배치 파서
   - `_SerpContainerParser(HTMLParser)`: 외부 파서(BeautifulSoup 등) 없이 Python 표준 `html.parser`만으로 PC(`#main_pack`)·모바일(`#ct`) 섹션 구조 파싱
   - `compare_pc_mobile_serp(keyword)`: 파워링크·브랜드검색·쇼핑·플레이스·클립·AI 브리핑·스마트블록·인기글/통합 피드 순서와 **블로그/UGC 첫 노출 순위(`first_blog_rank`)** 추출

6. **[naver_datalab.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_datalab.py)** (265줄) — NCP 데이터랩 (검색어 트렌드 · 쇼핑인사이트)
   - `get_search_trend(keywords, ...)`: 최대 5개 키워드 기간·단위·기기·성별 상대 검색지수(0~100) 조회
   - `get_shopping_keyword_trend(...)`, `get_shopping_keyword_demographics(...)`: 네이버 쇼핑 분야별 클릭 추이 + 기기/성별/연령대 비중 집계

7. **[naver_autocomplete.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_autocomplete.py)** (107줄) — 네이버 자동완성 수집기
   - `collect_autocomplete_keywords(keyword, expand_consonants=False)`: `ac.search.naver.com/nx/ac` 기본 10개 + `ㄱ~ㅎ` 초성 확장 수집

8. **[naver_batch.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/naver_batch.py)** (131줄) — 다중 키워드 일괄 분석 파이프라인
   - `parse_keyword_list(raw_text, max_keywords=50)`: 줄바꿈/쉼표 파싱 및 공백 무시 중복 제거
   - `analyze_keywords_batch(keywords, include_30d=True, ...)`: 5개 단위 검색량 배치 + 문서수 + 선택적 30일 발행량 + 행별 등급 계산

---

### B. 구글 수집 · 분석 모듈 (3개)

9. **[google_autocomplete.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/google_autocomplete.py)** (197줄) — 무료 구글 자동완성 & 한국 도메인 분류기
   - `collect_google_autocomplete(keyword, expand_consonants=False)`: `suggestqueries.google.com/complete/search` 무료 수집
   - `unwrap_google_url(url)`: DataForSEO 응답의 `google.com/url?q=...` 리다이렉트 URL 자동 복원
   - `classify_domain_type(url)`: 한국 시장 특화 12종 분류 (`티스토리`, `네이버 블로그`, `외부 블로그`, `일반 웹/워드프레스`, `유튜브`, `위키/백과`, `쇼핑/커머스`, `언론/뉴스`, `공공/기관/교육`, `SNS/커뮤니티`, `네이버 카페/지식iN`)

10. **[google_dataforseo.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/google_dataforseo.py)** (359줄) — DataForSEO v3 (유료 크레딧)
    - `test_dataforseo_connection()`: 잔액 확인 (`/v3/appendix/user_data`, 무료)
    - `get_google_keyword_metrics(keyword)`: 구글 KR 월간 검색량, CPC(\$/원), 광고 경쟁지수, 최근 12개월 추이 (`~$0.075/회`)
    - `get_google_related_keywords(keyword)`: 연관 키워드·CPC 표 + 띄어쓰기 중복 제거 (`~$0.075/회`)
    - `get_google_serp_dataforseo(keyword)`: 오가닉 TOP 10, 웹문서수, **AI Overview(비동기 로딩) + 인용 출처**, PAA (`~$0.032/회`)

11. **[google_serper.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/google_serper.py)** (154줄) — Serper.dev (가입 시 2,500회 무료)
    - `get_google_serp_serper(keyword)`: DataForSEO SERP와 **완전히 동일한 반환 스키마**로 TOP 10·도메인 분포·PAA·관련 검색어 파싱 (`자동 선택` 모드에서 우선 사용되어 크레딧 절약)

---

### C. 점수 · 리포트 · 영구 저장소 모듈 (3개)

12. **[keyword_scoring.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/keyword_scoring.py)** (729줄) — 15단계(`S+ ~ D-`) 공략 등급 엔진
    - `_grade_from_score(score)`: 0~100점을 블랙키위와 동일한 15단계(`S+ ≥93` ~ `D- <14`) 및 배지 색상으로 매핑
    - `classify_saturation_tier(sat_pct)`: 블랙키위 포화도 구간 (`<5% 매우 낮음`, `<10% 낮음`, `<30% 보통`, `<50% 높음`, `<100% 매우 높음`, `≥100% 과포화`)
    - `evaluate_keyword_opportunity(...)`: **네이버 종합 점수** (월간 검색량 25 + 블로그·카페 합산 월간 포화도 25 + 누적 포화도/문서규모 캡 20 + 상위 10개 최신성 15 + 모바일 섹션 배치 15 + **상단 쇼핑/광고/대형문서 현실화 보정 최대 -25점**)
    - `evaluate_google_opportunity(...)`: **구글·애드센스 종합 점수** (구글 검색량 20 + 예상 CPC 20 + 12개월 추세 10 + 광고입찰 5 + 웹문서량 10 + 1페이지 블로그 진입여지 25 + AI Overview 리스크 10; 무료 SERP 단독 모드 시 자동 100점 환산)

13. **[report_formatter.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/report_formatter.py)** (264줄) — AI 채팅창 복사용 마크다운 빌더
    - `build_naver_ai_report(...)`, `build_batch_ai_report(...)`, `build_google_ai_report(...)`: AI 프롬프트 + 핵심 지표 + 표를 깔끔한 Markdown으로 직렬화

14. **[history_store.py](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/services/history_store.py)** (373줄) — SQLite 영구 기록 저장소
    - `save_history_entry()`, `list_history()`, `get_history_detail()`, `delete_history_entry()`, `prune_history()`, `export_history_json()`, `import_history_json()`, `get_history_stats()`
    - `_serialize_obj()` / `_deserialize_obj()`: `pandas.DataFrame`을 `{"__type__": "dataframe", "columns": [...], "records": [...]}` 형식으로 무손실 JSON 직렬화/복원

---

## 5. 외부 API 엔드포인트 및 비용 명세

| API / 소스 | 엔드포인트 | 인증 방식 | 비용 / 한도 | 담당 모듈 |
|---|---|---|---|---|
| 네이버 검색광고 | `GET https://api.searchad.naver.com/keywordstool` | HMAC-SHA256 (`CUSTOMER_ID`, `ACCESS_LICENSE`, `SECRET_KEY`) | **무료** | `naver_ad.py` |
| NCP 블로그 검색 | `GET https://naverapihub.apigw.ntruss.com/search/v1/blog` | `X-NCP-APIGW-API-KEY-ID / KEY` | **무료** (일 25,000회) | `naver_hub.py`, `naver_blog_activity.py` |
| NCP 카페글 검색 (선택) | `GET https://naverapihub.apigw.ntruss.com/search/v1/cafearticle` | 동일 NCP 키 (콘솔 체크박스 활성화) | **무료** (일 25,000회) | `naver_hub.py` |
| NCP 데이터랩 | `POST https://naverapihub.apigw.ntruss.com/search-trend/v1/search`<br>`POST .../shopping/v1/category/keywords` | 동일 NCP 키 | **무료** (일 1,000회) | `naver_datalab.py` |
| 네이버 자동완성 · SERP · 카페 웹 | `ac.search.naver.com`, `search.naver.com`, `m.search.naver.com` | **키 불필요** | **무료** | `naver_autocomplete.py`, `naver_serp.py`, `naver_cafe_activity.py` |
| 구글 자동완성 | `GET https://suggestqueries.google.com/complete/search` | **키 불필요** | **무료** | `google_autocomplete.py` |
| Serper.dev | `POST https://google.serper.dev/search` | `X-API-KEY` | 가입 시 **2,500회 무료** | `google_serper.py` |
| DataForSEO v3 | `POST https://api.dataforseo.com/v3/keywords_data/google_ads/...`<br>`POST .../serp/google/organic/live/advanced` | HTTP Basic Auth (`LOGIN`, `PASSWORD`) | 유료 (검색량 ~\$0.075, 연관 ~\$0.075, SERP ~\$0.032) | `google_dataforseo.py` |

---

## 6. SQLite 데이터베이스 스키마 (`data/keyword_history.db`)

```mermaid
erDiagram
    search_history {
        INTEGER id PK "AUTOINCREMENT"
        TEXT searched_at "YYYY-MM-DD HH:MM:SS (INDEX)"
        TEXT mode "naver | google | batch (INDEX)"
        TEXT keyword "조회 키워드 (INDEX)"
        INTEGER monthly_search "월간 총 검색량"
        INTEGER blog_30d "최근 30일 블로그 발행량"
        INTEGER cafe_30d "최근 30일 카페 발행량"
        INTEGER doc_count "블로그 누적 또는 구글 웹문서수"
        REAL saturation_pct "월간 콘텐츠 포화도(%)"
        REAL cpc_usd "구글 예상 CPC ($)"
        TEXT grade "15단계 등급 라벨 (예: C+ (경쟁 다소 높음))"
        INTEGER score "종합 점수 (0~100)"
        TEXT verdict "쉬운 한줄 판정"
        TEXT payload_json "전체 결과 + DataFrame JSON 스냅샷"
    }
```

- **인덱스:** `idx_history_searched_at (searched_at DESC)`, `idx_history_mode_kw (mode, keyword)`
- **외부 활용 팁:** 일반 SQLite 파일이므로 Python `sqlite3`, DBeaver, Excel(CSV 내보내기), Power BI 등에서 바로 열어 나만의 키워드 황금 데이터베이스로 통계 분석할 수 있습니다.

---

## 7. 데이터 처리 흐름 (네이버 분석 예시)

```mermaid
sequenceDiagram
    actor User as 사용자
    participant UI as app.py (Streamlit)
    participant AD as naver_ad.py
    participant HUB as naver_hub.py
    participant ACT as blog/cafe_activity + serp
    participant SCORE as keyword_scoring.py
    participant DB as history_store.py (SQLite)

    User->>UI: 키워드 입력 ("구찌 지갑")
    UI->>AD: get_related_keywords("구찌 지갑")
    AD-->>UI: 전체 연관 키워드 + 월간 검색량
    UI->>HUB: 상위 N개(세부 우선) get_blog_doc_count()
    HUB-->>UI: 블로그 누적 문서수 + 포화도
    UI->>ACT: 30일 블로그 발행량 · 카페 30일 · PC/MO SERP (10분 캐시)
    ACT-->>UI: vol_info, fresh_info, cafe_info, serp_info
    UI->>SCORE: evaluate_keyword_opportunity(...)
    SCORE-->>UI: 15단계 등급 · 점수 · 한줄 판정 · 배점표
    UI->>DB: save_history_entry(..., payload_json)
    DB-->>UI: 영구 저장 완료
    UI-->>User: 대시보드 렌더링 + AI 복사 리포트 제공
```

---

## 8. 이 프로그램을 다양하게 확장·활용하는 5가지 실전 아이디어

`services/` 계층이 UI와 완전히 분리되어 있어 아래와 같은 확장이 아주 쉽습니다.

### 활용 1. 파이썬 자동화 스크립트에서 `services/` 직접 호출 (헤드리스 모드)
Streamlit을 켜지 않고도 내 PC나 스케줄러에서 바로 키워드를 대량 발굴해 엑셀/텔레그램으로 보낼 수 있습니다.

```python
from dotenv import load_dotenv
from services.naver_ad import get_related_keywords
from services.naver_hub import get_blog_doc_count
from services.naver_blog_activity import estimate_30d_blog_volume
from services.keyword_scoring import evaluate_keyword_opportunity

load_dotenv()  # .env 자동 로드

kw = "겨울 캠핑 난로"
df = get_related_keywords(kw)
main = df.iloc[0]
docs = get_blog_doc_count(kw)
vol30 = estimate_30d_blog_volume(kw)
res = evaluate_keyword_opportunity(
    monthly_search=int(main["총검색량"]),
    doc_count=docs,
    vol_info=vol30,
    ad_competition=str(main["경쟁정도"]),
)
print(res["grade_label"], res["score"], res["one_line_verdict"])
```

### 활용 2. 매일/매주 키워드 랭킹·발행량 자동 추적기 (트렌드 워치)
- `services/naver_batch.py` + `services/history_store.py`를 Windows 작업 스케줄러(또는 `/schedule`)로 주 1회 실행해 관심 키워드 20개를 자동 기록 → `data/keyword_history.db`에 시계열 데이터가 쌓이며, 앱의 **「같은 키워드 과거 변화 추이 비교」**에서 시즌 성수기 진입 시점을 자동 포착!

### 활용 3. AI 블로그 자동 초안 작성 파이프라인 연결
- 현재 `report_formatter.py`가 만드는 마크다운 리포트를 수동 복사(`Ctrl+V`)하는 대신, **Gemini API / OpenAI API**를 `services/ai_writer.py`로 하나만 추가하면 **"키워드 분석 → S~A급 필터링 → SEO 제목 5개 + 목차 + 초안 자동 생성"** 원스톱 툴로 확장 가능!

### 활용 4. 웹 서비스 / 사내 API 서버화 (FastAPI 백엔드)
- `services/*.py`를 그대로 두고 `api.py` (FastAPI)만 얇게 얹으면, **웹 프론트엔드(Next.js/React)·모바일 앱·노션/구글시트 웹훅**에서 REST API로 호출할 수 있습니다. (내 API 키는 서버에만 숨기고 사용자별 일일 호출 횟수 제한 적용 가능)

### 활용 5. 나만의 황금 키워드 DB 데이터 마이닝
- `data/keyword_history.db`에 몇 달간 쌓인 수백~수천 개 키워드를 SQL로 쿼리:
  ```sql
  SELECT keyword, monthly_search, blog_30d, cafe_30d, saturation_pct, grade, score
  FROM search_history
  WHERE mode = 'naver' AND score >= 70
  ORDER BY score DESC, monthly_search DESC;
  ```
  → 내가 과거에 찾았던 **A- 이상 황금 키워드 리스트**만 즉시 추려 글감 백로그(콘텐츠 캘린더)로 관리 가능!

---

## 9. 수정·배포 시 꼭 기억할 주의사항

1. **보안 (절대 금지):** `.env`, `.streamlit/secrets.toml`, `data/keyword_history.db`는 절대 GitHub나 배포 ZIP에 포함하지 마세요. (`.gitignore`와 `build_portable.py`의 `_security_audit()`가 자동 차단합니다.)
2. **모바일(Streamlit Cloud) 반영:** 코드 수정 후 `모바일_업데이트.bat` 실행 (`update_mobile.py`가 `.env` 제외 확인 + `pull --rebase` + `push` 자동 수행).
3. **포터블 PC 재배포:** 코드 수정 후 `포터블_배포판_만들기.bat` 실행 → `release/MyKeywordTool_Portable.zip` 자동 갱신.
4. **DataForSEO 크레딧 관리:** `google_dataforseo.py`의 검색량/연관/SERP는 호출당 과금되므로 테스트 시에는 `app.py`의 1시간 캐시와 `history_store.py` 저장 기록을 재활용하세요.
