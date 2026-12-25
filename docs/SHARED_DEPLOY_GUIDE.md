# 30명 공유용 `Naver Lite` 운영 · 배포 가이드

내 전용 **Pro 에디션(`main` 브랜치)**에서 새 기능을 먼저 개발·테스트하고, 충분히 검증된 시점에만 30명 공유용 **Naver Lite 에디션(`public` 브랜치)**으로 안전하게 배포하는 영구 운영 가이드입니다.

---

## 1. 전체 구조 (2중 안전장치)

| 구분 | GitHub 브랜치 | 에디션 설정 | 표시 탭 / 기능 | 대상 |
|---|---|---|---|---|
| **내 전용 (Pro)** | `main` | *(기본값 `pro`)* | 5개 탭 전체 (네이버 · 일괄 · 구글 · 조사기록 · 1/25 비교 집계) + CLI | 본인만 |
| **공유 웹 링크 (Lite)** | `public` | `APP_EDITION = "lite"` | 3개 탭 (네이버 키워드 · 다중 일괄 · 조사 기록) · 개인 세션 기록 격리 · API 키 파일 1초 불러오기 | 맥·폰·웹 사용자 |
| **공유 포터블 ZIP (Lite)** | `public` 빌드 | `edition_config.json` (`lite`) | 3개 탭 · 본인 PC `.env` 키 영구 저장 · 본인 PC SQLite 영구 기록 | 윈도우 PC 사용자 |

- **내가 `main`에서 5월에 새 기능을 개발·푸시해도 `public` 브랜치(30명 화면)는 1도 변하지 않습니다.**
- **원할 때만 `공유버전_업데이트.bat`을 실행**해 `main` → `public`으로 반영하면 됩니다.

---

## 2. 30명 공유용 웹 링크(Streamlit Cloud) 최초 1회 개설 방법 (1분)

1. [share.streamlit.io](https://share.streamlit.io) 접속 → 오른쪽 위 **`Create app`** 클릭
2. **`Deploy a public app from GitHub`** (또는 기존 저장소 선택) → 아래 3칸 입력:
   - **Repository:** `taklaoshi-lab/my-keyword-tool`
   - **Branch:** **`public`** *(★ 중요: `main`이 아니라 반드시 `public` 선택!)*
   - **Main file path:** `app.py`
3. **`Advanced settings` → `Secrets`** 칸에 아래 2~3줄 입력 후 **`Deploy`**:

```toml
APP_EDITION = "lite"
LITE_USE_JAN25 = "false"
# 선택: 지정된 30명만 들어오게 비밀번호를 걸고 싶다면 아래 주석(#)을 풀고 비밀번호 입력
# APP_PASSWORD = "원하는_공유비밀번호"
```

> **주의:** 30명 공유용 웹 앱의 `Secrets`에는 **본인의 네이버 API 키를 넣지 마세요!**  
> 비워두면 각 사용자가 본인 네이버 API 키를 입력하고 **「내 API 키 파일 1초 저장 · 불러오기」**로 편하게 본인 한도를 쓰게 됩니다.  
> 또한 공유 웹 모드에서는 **접속자별 브라우저 세션으로 조사 기록이 자동 분리**되어 30명끼리 검색 기록이 절대 섞이지 않습니다.

---

## 3. 윈도우 포터블 ZIP (`MyKeywordTool_NaverLite.zip`) 전달 방법

- 배포 파일 경로: `release/MyKeywordTool_NaverLite.zip`
- 받는 분 안내:
  1. 압축 해제 후 **`API_키_5분_발급가이드.html`**을 열어 무료 네이버 API 키 발급
  2. **`Start_KeywordTool.bat`** 더블클릭 → 사이드바에 API 키 입력 후 **`네이버 API 키 저장하기`** 클릭 (이후 자동 로그인 + 조사 기록 영구 보관)
- 추후 업데이트 전달 시: 새 버전 파일을 기존 폴더에 덮어쓰기해도 **`.env`(개인 API 키)와 `data/keyword_history.db`(개인 조사 기록)는 100% 보존**됩니다.

---

## 4. 앞으로 반복하는 업데이트 방법 (1/25 패치 · 5월 신기능 등)

1. **평소 내 혼자 개발 · 모바일 테스트 (`30명 영향 0%`):**
   - 평소처럼 `main`에서 수정 후 **`모바일_업데이트.bat`** 실행 → 내 PC·내 모바일(Pro)에서만 먼저 테스트
2. **30명 공유 버전에도 업데이트 반영하고 싶을 때:**
   - **`공유버전_업데이트.bat`** 더블클릭 → `y` 입력
   - 자동으로 `main` → `origin/public` 푸시 (웹 링크 30명에게 10~30초 후 자동 반영) + 원하면 `MyKeywordTool_NaverLite.zip`도 즉시 재생성!
3. **1월 25일 이후 공유 버전에 신규 웹 발행량 엔진 켜는 법:**
   - **공유 웹 링크:** Streamlit Cloud 공유 앱의 `Settings → Secrets`에서 `LITE_USE_JAN25 = "true"`로 1줄 변경 → `Save` (즉시 적용!)
   - **포터블 Lite ZIP:** `.venv\Scripts\python.exe build_portable.py --edition lite --jan25` 실행 후 새 ZIP 전달
