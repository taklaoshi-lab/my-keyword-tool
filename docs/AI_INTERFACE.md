# 외부 AI 연동 설명서 (`AI_INTERFACE.md`)

> **대상 독자:** 상품 발굴 · 시장 분석 · 경쟁 콘텐츠 조사 · 블로그 자동화 스킬을 실행하는 외부 AI 에이전트.  
> 이 문서만으로 브라우저나 Streamlit을 열지 않고 `my-keyword-tool`을 직접 호출하고 결과를 안전하게 해석할 수 있습니다.

---

## 1. 실행 경로 및 호출 규격 (Windows)

- **프로젝트 루트:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool`
- **Python 인터프리터:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool\.venv\Scripts\python.exe`
- **CLI 스크립트:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool\keyword_cli.py`
- **Streamlit 실행 필요 여부:** **불필요** (`keyword_cli.py`는 `streamlit`을 import하지 않습니다.)
- **출력 규약:**
  - `stdout`: **항상 순수 UTF-8 JSON** (`allow_nan=False`).
  - `stderr`: 진단/오류 로그 전용. **JSON 파싱은 반드시 `stdout`만 사용하세요.**
  - 파일 저장이 필요할 때는 `--output <path.json>`을 함께 전달하세요.

### PowerShell 안전 호출 템플릿
```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
& "C:\Users\TAK\Desktop\MyApps\my-keyword-tool\.venv\Scripts\python.exe" `
  "C:\Users\TAK\Desktop\MyApps\my-keyword-tool\keyword_cli.py" `
  detail "펫캠" --compact
```

---

## 2. AI 자동화 단계별 추천 호출 워크플로 (비용 · API 호출 최소화)

외부 AI는 처음부터 모든 후보 키워드에 `detail`을 호출하지 말고, 아래 **4단계 깔때기(Funnel)** 순서로 호출하세요.

| 단계 | 목적 | 추천 명령어 | 권장 규모 | API 부담 |
|---|---|---|---|---|
| **0. 사전 점검** | 환경·키 정상 여부 확인 | `health --test-connections` | 1회 | 최소 |
| **1. 키워드 확장** | 세부 키워드 후보 발굴 | `related "시드" --only-containing --limit 50`<br>`autocomplete "시드" --expand` | 시드 1~3개 | 매우 낮음 |
| **2. 1차 수요 필터** | 검색량 유무·규모만 빠르게 확인 | `volume --file candidates.json --compact` | 50~100개 | 매우 낮음 (5개당 1회) |
| **3. 경쟁력 선별** | 누적 문서수 → 30일 발행량 2단 압축 | `batch --file step2.json --level basic --no-save`<br>`batch --file step3.json --level standard` | basic 20~30개<br>standard 10~15개 | 중간 |
| **4. 정밀 분석** | 최종 후보의 카페·SERP·상위글 URL/요약·종합등급 확인 | `detail "최종후보"` | 3~5개 | 높음 |
| **5. 시즌성 확인** | 최종 후보 트렌드 비교 | `trend "후보1,후보2,후보3" --period 1년` | 1~5개 | 매우 낮음 (1회) |

> **중요:** `batch`의 `evaluation.type`은 **`"preliminary"`(간이 평가)** 이며, `detail`의 `evaluation.type`은 **`"comprehensive"`(최종 종합 평가)** 입니다. **반드시 `batch`로 후보를 선별한 뒤 `detail` 결과로 최종 의사결정을 내리세요.**

---

## 3. 명령어별 입력 · 반환 요약

| 명령어 | 필수 인자 | 주요 옵션 | 반환 핵심 필드 |
|---|---|---|---|
| `volume` | 키워드(들) / `--file` / `--stdin` | `--force-refresh`, `--max-age`, `--compact`, `--output` | `search_volume.{pc,mobile,total,status,is_estimated}`, `ad_competition`, `data_quality` |
| `related` | 단일 `keyword` | `--limit N`, `--only-containing` | `results[].{keyword,contains_seed,search_volume,ad_competition}`, `summary.truncated` |
| `autocomplete` | 단일 `keyword` | `--expand`, `--limit N` | `results[].{rank,keyword,seed_keyword,source}` |
| `batch` | 키워드(들) / `--file` / `--stdin` | `--level volume\|basic\|standard`, `--chunk-size 50`, `--no-save` | `search_volume`, `competition`, `evaluation(preliminary)`, `data_quality` |
| `detail` | 단일 `keyword` | `--related-limit 20`, `--no-cafe`, `--no-serp`, `--no-related`, `--no-autocomplete`, `--no-save` | `search_volume`, `competition(블로그+카페+전체)`, `evaluation(comprehensive)`, `top_blogs.items(URL+요약)`, `top_cafes.items(URL+요약)`, `serp(PC/MO)`, `related_keywords`, `autocomplete_keywords`, `data_quality` |
| `serp` | 단일 `keyword` | `--force-refresh`, `--max-age` | `pc.{first_blog_rank,ad_count,sections}`, `mobile.{...}` |
| `trend` | 1~5개 키워드 | `--period`, `--unit`, `--device`, `--gender` | `series.{키워드: [{period, ratio}]}` |
| `history` | 없음 | `--keyword`, `--days`, `--mode`, `--limit`, `--id` | 기존 SQLite 영구 조사 기록 목록 또는 ID 상세 스냅샷 |
| `health` | 없음 | `--test-connections` | 키 설정 boolean, 의존성, DB 상태, 연결 테스트 결과 |

---

## 4. 실제 반환 JSON 예시 (2026-12-10 실측 검증 결과)

### 4.1 `volume` 실제 반환 예시 (일부 발췌)
```json
{
  "schema_version": "1.0",
  "scoring_version": "2.1",
  "command": "volume",
  "status": "success",
  "analyzed_at": "2026-12-10T11:59:36+09:00",
  "summary": {
    "requested_count": 7,
    "deduplicated_count": 7,
    "returned_count": 7,
    "success_count": 7,
    "failed_count": 0,
    "not_found_count": 0,
    "cache_hits": 0,
    "truncated": false
  },
  "api_usage": {
    "paid_apis_called": false,
    "calls": { "naver_ad": 2 }
  },
  "results": [
    {
      "keyword": "펫캠",
      "normalized_keyword": "펫캠",
      "status": "success",
      "search_volume": {
        "pc": 430,
        "mobile": 1520,
        "total": 1950,
        "status": "ok",
        "is_estimated": false
      },
      "ad_competition": "high",
      "ad_competition_kr": "높음",
      "data_quality": {
        "warnings": [],
        "warning_codes": [],
        "missing_fields": [],
        "has_high_severity_warning": false
      },
      "error": null,
      "cache": { "hit": false, "collected_at": "2026-12-10T11:59:36+09:00" }
    }
  ],
  "warnings": [],
  "errors": []
}
```

### 4.2 `detail "펫캠"` 실제 반환 예시 (핵심 발췌)
```json
{
  "schema_version": "1.0",
  "scoring_version": "2.1",
  "command": "detail",
  "status": "success",
  "analyzed_at": "2026-12-10T12:00:04+09:00",
  "api_usage": {
    "paid_apis_called": false,
    "calls": { "naver_ad": 1, "ncp_blog": 6, "naver_web_cafe": 1, "naver_web_serp": 2, "naver_web_ac": 1 }
  },
  "results": [
    {
      "keyword": "펫캠",
      "normalized_keyword": "펫캠",
      "status": "success",
      "search_volume": { "pc": 430, "mobile": 1520, "total": 1950, "status": "ok", "is_estimated": false },
      "competition": {
        "blog_total": 17142,
        "blog_30d": 853,
        "blog_30d_method": "binary_exact",
        "blog_30d_reliability": "정확 집계",
        "cafe_30d": 128,
        "cafe_30d_status": "ok",
        "total_content_30d": 981,
        "blog_monthly_saturation_ratio": 0.4374,
        "blog_monthly_saturation_percent": 43.74,
        "total_monthly_saturation_ratio": 0.5031,
        "total_monthly_saturation_percent": 50.31,
        "total_saturation_tier": "매우 높음",
        "cumulative_saturation_ratio": 8.7908,
        "cumulative_saturation_percent": 879.08,
        "ad_competition": "high"
      },
      "evaluation": {
        "type": "comprehensive",
        "grade": "C",
        "grade_label": "C (경쟁 높음)",
        "score": 38,
        "scoring_version": "2.1",
        "one_line_verdict": "경쟁 부담! 이 키워드 단독보다 아래 연관·자동완성에서 세부 롱테일 키워드로 쪼개 공략하세요.",
        "used_metrics": ["monthly_search", "blog_total_docs", "blog_30d", "cafe_30d", "top_blog_freshness", "mobile_serp_layout"],
        "missing_metrics": []
      },
      "top_blogs": {
        "freshness": { "count": 10, "avg_age_days": 29.4, "within_30d_ratio": 60.0 },
        "items": [
          {
            "rank": 1,
            "title": "강아지 펫캠 와이파이 없이도 간식을 줄 수 있을까?",
            "blogger_name": "김씨네 라이프랩",
            "post_date": "2026-12-07",
            "age_days": 3,
            "url": "https://blog.naver.com/kimcne75/224501322512",
            "summary": "외출 중 펫캠 연결이 끊기면 간식은 어떻게 줄까? ..."
          }
        ]
      },
      "serp": {
        "pc": { "first_blog_rank": 7, "ad_count": 2, "has_shopping": true },
        "mobile": { "first_blog_rank": 6, "ad_count": 2, "has_shopping": true }
      },
      "data_quality": {
        "warning_codes": ["INCONSISTENT_SOURCE_SCOPE"],
        "missing_fields": [],
        "has_high_severity_warning": false
      }
    }
  ]
}
```

---

## 5. 외부 AI의 데이터 해석 및 오류 대응 규칙 (필수 준수)

1. **`search_volume.status` 판별 규칙:**
   - `"ok"`: 확정 수치 사용. (`total == 0`인 경우도 실제 0회로 확정된 값!)
   - `"estimated"`: 네이버 API `< 10` 응답으로 5로 치환됨. 소규모 롱테일이므로 단독 수치 과신 금지.
   - `"not_found"`: **`total: null` — 검색량 0이 아니라 API 미등록/신조어 상태.** 즉시 버리지 말고 `blog_total`·`blog_30d`·`autocomplete`·띄어쓰기 변형 키워드로 교차 검증하세요.
   - `"api_error"`: **`total: null` — 일시적 호출 실패.** 종료코드가 `2` 또는 `1`이면 해당 키워드만 추출해 1~2회 재시도하세요.
2. **`data_quality.warning_codes` 대응 규칙:**
   - `VOLUME_EXCEEDS_TOTAL_DOCS`: 30일 추정 발행량이 누적 문서수를 초과함 → 월간 포화도·등급을 보수적으로 재검토.
   - `LOW_ESTIMATION_RELIABILITY`: 1~3일 단기 표본 역산 또는 `capped_high` → 초고발행 레드오션 참고치로만 활용.
   - `MISSING_SEARCH_VOLUME`: `evaluation.grade == "PENDING"` 상태 → 등급 기준 제외 금지, 별도 보류 목록 유지.
   - `API_PARTIAL_FAILURE`: 일부 하위 모듈(SERP/카페 등) 누락 → `evaluation.missing_metrics` 확인 후 필요 시 해당 서브 명령(`serp` 등)만 보충 호출.
   - `INCONSISTENT_SOURCE_SCOPE`: 블로그 공식 API와 웹 카페 검색의 색인 범위 차이 안내(정보성 경고).
3. **종료코드별 대응:**
   - `0`: 정상 진행
   - `2` (`partial_success`): 성공 항목은 즉시 활용하고 `results[i].status != "success"`인 항목만 선별 재시도
   - `1` (`error`): `errors[]` 확인. 인증 오류(`401`/`403`)면 재시도하지 말고 사용자에게 `.env` 확인 요청.

---

## 6. 캐시 및 과거 조사 기록 활용법

- **캐시 (`analysis_cache`):** 동일 명령어+키워드+옵션+평가버전으로 재호출 시 자동으로 로컬 SQLite 캐시를 재활용합니다 (`cache.hit: true`, API 호출 0회).
  - 최신 데이터가 꼭 필요하면 `--force-refresh`
  - 예: 2시간 이내 결과만 허용하려면 `--max-age 2h`
- **조사 기록 (`search_history`):** `history --keyword "홈캠" --days 30`으로 사용자가 과거 UI/CLI에서 조사한 기록을 API 비용 0원으로 먼저 탐색할 수 있습니다. (단, 오래된 기록의 `searched_at` 시각을 반드시 확인하고 최신 데이터와 혼동하지 마세요.)

---

## 7. 현재 CLI가 지원하지 않는 기능 & 주의사항

- **지원하지 않음 (외부 AI 스킬 담당):** 소비자 심리/욕구 분석, 실제 쇼핑몰 판매 상품 선정·가격 비교, 최종 블로그 글 작성, 자동 포스팅.
- **구글 유료 API (`DataForSEO`):** 이번 버전 CLI는 네이버 분석 전용이며, 유료 DataForSEO는 자동 호출하지 않습니다. (구글 분석은 기존 Streamlit 탭 또는 추후 P2 CLI 확장으로 분리)
- **네이버 카페 누적 문서수 (`cafe_total`):** NCP 콘솔에서 `검색 > 카페글`이 활성화된 경우에만 숫자가 채워지며, 미활성화 시 `null`로 반환됩니다.
- **보안:** `.env` 키·비밀번호는 어떤 명령어(`health` 포함)에서도 절대 반환되지 않습니다.
