# JSON 반환 데이터 스키마 설명서 (`JSON_SCHEMA.md`)

> 기계 판독 가능한 JSON Schema (Draft 2020-12) 파일은 [response.schema.json](file:///C:/Users/TAK/Desktop/MyApps/my-keyword-tool/docs/response.schema.json) 에 함께 제공됩니다.

---

## 1. 공통 최상위 봉투 (Envelope)

모든 `keyword_cli.py` 명령어는 아래 최상위 JSON 구조를 반환합니다.

| 필드 | 자료형 | 필수 | null 허용 | 설명 |
|---|---|:---:|:---:|---|
| `schema_version` | `string` | O | X | 스키마 버전 (현재 `"1.0"`) |
| `scoring_version` | `string` | O | X | 등급 산출 엔진 버전 (현재 `"2.1"`) |
| `command` | `string` | O | X | 실행된 명령어 (`volume`, `related`, `autocomplete`, `batch`, `detail`, `serp`, `trend`, `history`, `health`, `help`) |
| `status` | `string` | O | X | `"success"` \| `"partial_success"` \| `"error"` |
| `analyzed_at` | `string` | O | X | ISO-8601 타임스탬프 (KST `+09:00`, 예: `"2026-12-10T12:00:04+09:00"`) |
| `summary` | `object` | O | X | 요청/반환/성공/실패/캐시히트/잘림(`truncated`) 등 집계 정보 |
| `api_usage` | `object` | O | X | `paid_apis_called` (`boolean`, 항상 `false`), `calls` (`{api_name: count}`) |
| `results` | `array` | O | X | 명령어별 결과 객체 배열 (실패/미확인 키워드도 삭제하지 않음) |
| `warnings` | `array<object>` | O | X | 전역 경고 목록 (`{code, message, severity?}`) |
| `errors` | `array<object>` | O | X | 전역 오류 목록 (`{code, message}`) |

---

## 2. 표준 상태 코드 및 단위 규약

### 2.1 `search_volume.status`
| 코드 | 의미 | `total` 값 |
|---|---|---|
| `"ok"` | 정상 조회 (실제 `0` 포함) | `integer >= 0` |
| `"estimated"` | `< 10` 응답이 포함되어 추정치(`5`)로 치환됨 | `integer` (예: `5`, `10`, `25`...) |
| `"not_found"` | API 정상 응답이나 해당 키워드 미존재 | `null` |
| `"api_error"` | 네트워크/HTTP/파싱 오류 | `null` |
| `"not_requested"` | 해당 지표를 요청하지 않음 | `null` |

### 2.2 포화도 단위 구분 (비율 vs 백분율)
- `*_ratio`: `발행량 / 월간검색량` 순수 비율 (예: `0.4374`)
- `*_percent`: `(발행량 / 월간검색량) * 100` 백분율 (예: `43.74` → 43.74%)
- 검색량이 `not_found`/`api_error`이거나 `0`인 경우 두 필드 모두 **`null`** 로 반환합니다.

### 2.3 데이터 품질 경고 코드 (`data_quality.warning_codes`)
| 코드 | 심각도 | 발생 조건 |
|---|---|---|
| `VOLUME_EXCEEDS_TOTAL_DOCS` | `high` | `blog_30d > blog_total` (예: 단기 표본 역산치 또는 색인 범위 불일치) |
| `MISSING_SEARCH_VOLUME` | `high` | `search_volume.total`이 `null` 또는 `not_found`/`api_error`/`not_requested` |
| `NEGATIVE_METRIC_VALUE` | `high` | 검색량·문서수·발행량 중 음수 값 감지 |
| `LOW_ESTIMATION_RELIABILITY` | `medium` | 블로그 30일 발행량이 `capped_high`이거나 3일 이하 단기 표본 역산 (`extrapolated`) |
| `API_PARTIAL_FAILURE` | `medium` | 해당 키워드 분석 중 하나 이상의 하위 API 호출 실패 |
| `INCONSISTENT_SOURCE_SCOPE` | `low` | 서로 다른 수집 출처 결합(NCP 블로그 API + 웹 카페 검색) 또는 `< 10` 추정 검색량 |

---

## 3. 핵심 객체 상세 스키마 (`batch` / `detail`)

### 3.1 `search_volume`
| 필드 | 자료형 | null 허용 | 설명 |
|---|---|:---:|---|
| `pc` | `integer` | O | 월간 PC 검색량 |
| `mobile` | `integer` | O | 월간 모바일 검색량 |
| `total` | `integer` | O | 월간 총 검색량 (`pc + mobile`) |
| `status` | `string` | X | `ok` \| `estimated` \| `not_found` \| `api_error` \| `not_requested` |
| `is_estimated` | `boolean` | X | `< 10` 추정 포함 여부 |

### 3.2 `competition`
| 필드 | 자료형 | null 허용 | 설명 |
|---|---|:---:|---|
| `blog_total` | `integer` | O | 네이버 블로그 누적 문서수 (NCP 공식 API) |
| `blog_30d` | `integer` | O | 최근 30일 블로그 발행량 |
| `blog_30d_method` | `string` | O | `exact` \| `binary_exact` \| `extrapolated` \| `capped_high` |
| `blog_30d_reliability` | `string` | O | 한국어 신뢰도 라벨 (예: `"정확 집계"`, `"14일 표본 · 신뢰도 높음"`) |
| `cafe_30d` | `integer` | O | 최근 30일 네이버 카페 발행량 (`detail` 전용, `batch`에서는 `null`) |
| `cafe_30d_status` | `string` | X | `ok` \| `api_error` \| `not_requested` |
| `cafe_total` | `integer` | O | NCP 카페글 API 활성화 시 누적 문서수 (미활성화 시 `null`) |
| `total_content_30d` | `integer` | O | `blog_30d + cafe_30d` (`detail` 전용) |
| `blog_monthly_saturation_ratio` / `_percent` | `number` | O | 블로그 30일 ÷ 검색량 (`detail`) |
| `monthly_saturation_ratio` / `_percent` | `number` | O | 블로그 30일 ÷ 검색량 (`batch`) |
| `total_monthly_saturation_ratio` / `_percent` | `number` | O | 전체(블로그+카페) 30일 ÷ 검색량 (`detail`) |
| `cumulative_saturation_ratio` / `_percent` | `number` | O | 블로그 누적문서수 ÷ 검색량 |
| `ad_competition` | `string` | O | `"low"` \| `"medium"` \| `"high"` |

### 3.3 `evaluation`
| 필드 | 자료형 | null 허용 | 설명 |
|---|---|:---:|---|
| `type` | `string` | X | `"preliminary"` (간이 평가) \| `"comprehensive"` (최종 종합 평가) |
| `grade` | `string` | X | 15단계 (`S+`~`D-`) 또는 `"PENDING"` (보류) / `"ERROR"` (오류) |
| `grade_label` | `string` | X | 한국어 설명 포함 등급 문자열 |
| `score` | `integer` | O | 0~100점 (보류/오류 시 `null`) |
| `scoring_version` | `string` | X | 현재 `"2.1"` |
| `used_metrics` | `array<string>` | X | 실제 점수 계산에 반영된 지표 목록 |
| `missing_metrics` | `array<string>` | X | 누락 또는 미요청 지표 목록 |
| `reasons` | `array<string>` | X | 핵심 판정 근거 문장 |

### 3.4 `top_blogs.items[]` & `top_cafes.items[]` (`detail` 전용)
- `top_blogs.items[]`: `{rank, title, blogger_name, post_date, age_days, url, summary}`
- `top_cafes.items[]`: `{rank, title, cafe_name, post_date, url, summary}`
- `url`과 `summary`는 네이버 API/웹 검색에서 실제 수집된 원문 URL과 요약문을 그대로 반환하며, 없는 경우 `null`로 처리합니다.
