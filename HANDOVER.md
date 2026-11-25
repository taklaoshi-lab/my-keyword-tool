# 프로젝트 현황 및 인수인계 문서: 나만의 키워드 분석기 (`my-keyword-tool`)

> **최종 업데이트:** 2026-11-25  
> **로컬 프로젝트 경로:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool`  
> **바탕화면 바로가기:** `C:\Users\TAK\Desktop\나만의 키워드 분석기.lnk`  
> **GitHub 저장소:** `https://github.com/taklaoshi-lab/my-keyword-tool` (`main` 브랜치)  
> **모바일 웹 배포:** Streamlit Community Cloud (`https://share.streamlit.io` 연동)

---

## 1. 전체 로드맵 및 완료 현황

블랙키위(BlackKiwi)와 유사한 개인용 네이버·구글 키워드 분석 대시보드(**Python + Streamlit 1.67.0**)의 **1·2·3단계 전체 구현 및 PC/모바일 배포 준비가 완료**되었습니다.

| 단계 | 주요 내용 | 상태 |
| :--- | :--- | :---: |
| **1단계: 네이버 기본판** | 네이버 검색광고 API + NCP `NAVER API HUB`(블로그 검색) 401 오류 해결(Client Secret 오입력 진단 및 공식 URL 최신화), PC/모바일 월간 검색량, 블로그 누적 문서수, 포화도, 광고 경쟁정도, 연관 키워드 표, CSV 다운로드 | ✅ 완료 |
| **2단계: 네이버 확장판** | ① NCP Data Lab(검색어트렌드 최대 5개 비교 · 쇼핑인사이트 추이/기기/성별/연령) ② 네이버 자동완성(`ac.search.naver.com/nx/ac`, 기본 + ㄱ~ㅎ 초성 확장 + 배치 검색량 조회) ③ 최근 30일 블로그 발행량 추정(정확 집계/이진 탐색/일평균 역산) & 상위 10개 최신성 분석 ④ PC·모바일 네이버 통합검색 섹션 배치 크롤링 | ✅ 완료 |
| **대시보드 고도화 & UX** | 듀얼 모드(라이트/다크) Noto Sans KR 테마(`.streamlit/config.toml`), 키워드 추천 등급(S~D / 100점, 월간 발행 포화도 실전 기준 `10/30/60/100%` 적용), 상단 2줄(4×2) 핵심 지표 재배치, `Enter` 자동 분석 폼, 최근 분석 히스토리 원클릭 전환, **다중 키워드 일괄 분석 탭(최대 50개 + 다중 트렌드 비교)** | ✅ 완료 |
| **3단계: 구글 분석 & 비교** | 하이브리드 구성: **무료 구글 자동완성**(ㄱ~ㅎ 확장, 키 불필요) + **DataForSEO v3**(월간 검색량·예상 CPC·경쟁정도·12개월 트렌드·월별 검색 비율·연관 키워드·TOP 10·웹문서수·도메인 분포·AI 개요 인용) + **Serper.dev**(TOP 10·웹문서수·도메인 분포·AI 개요·관련 질문) + **네이버 vs 구글 동시 비교** | ✅ 완료 *(구글 유료/체험 키 연동은 추후 선택)* |
| **PC 편의성 & 모바일 배포** | VSCode·검은 창 없이 실행되는 `launcher.pyw` + 바탕화면 바로가기 + 사이드바 `프로그램 종료`, Streamlit Cloud `st.secrets` & 선택형 `APP_PASSWORD` 잠금, `.gitignore` 보안 차단, `모바일_업데이트.bat`, `C:\Users\TAK\Desktop\MyApps\my-keyword-tool` 폴더 이전 및 `.venv` 재구축 | ✅ 완료 |

---

## 2. 현재 프로젝트 구조

```text
C:\Users\TAK\Desktop\MyApps\my-keyword-tool\
├── .env                          # 로컬 API 키 보관 (.gitignore 제외 — 절대 외부 노출 금지)
├── .gitignore                    # .env, secrets.toml, .venv, *.log 등 커밋 차단
├── .streamlit/
│   └── config.toml               # 듀얼 모드(라이트/다크) Noto Sans KR 대시보드 테마
├── .venv/                        # 새 경로 기준으로 재구축된 Python 가상환경 (Streamlit 1.67.0)
├── requirements.txt              # streamlit>=1.57.0, requests, pandas, python-dotenv
├── app.py                        # Streamlit 메인 대시보드 (네이버/일괄분석/구글 탭 + 클라우드 대응)
├── launcher.pyw                  # 검은 창 없이 실행되는 무창 런처 (중복 실행 방지)
├── 실행하기.bat                   # 기존 터미널 방식 원클릭 실행 스크립트
├── 모바일_업데이트.bat            # 원클릭 GitHub 푸시 → Streamlit Cloud 모바일 자동 업데이트
├── DEPLOY_MOBILE.md              # GitHub & Streamlit Community Cloud 모바일 배포 가이드
├── HANDOVER.md                   # 본 프로젝트 현황 및 인수인계 문서
└── services/
    ├── __init__.py
    ├── naver_ad.py               # 네이버 검색광고 API (연관 키워드 + 5개 배치 검색량 조회)
    ├── naver_hub.py              # NCP 블로그 검색 API + 키 형식 진단/연결 테스트
    ├── naver_datalab.py          # NCP Data Lab 검색어트렌드 · 쇼핑인사이트(추이/기기/성별/연령)
    ├── naver_autocomplete.py     # 네이버 자동완성 수집 (기본 + ㄱ~ㅎ 초성 확장)
    ├── naver_blog_activity.py    # 최근 30일 블로그 발행량 추정 + 정확도순 TOP 10 최신성 분석
    ├── naver_serp.py             # PC/모바일 네이버 통합검색 섹션 배치 파서 (표준 html.parser)
    ├── naver_batch.py            # 다중 키워드 일괄 분석 (최대 50개)
    ├── keyword_scoring.py        # 키워드 추천 등급(S~D / 100점) 및 공략 코멘트 엔진
    ├── google_autocomplete.py    # 무료 구글 자동완성 + 도메인 유형 분류기
    ├── google_dataforseo.py      # DataForSEO v3 (검색량·CPC·트렌드·연관·SERP·AI 개요·잔액테스트)
    └── google_serper.py          # Serper.dev (TOP 10·도메인 분포·AI 개요·관련질문·연결테스트)
```

---

## 3. 확인된 공식 API 엔드포인트 및 환경 변수

### NCP `NAVER API HUB` (모두 실서버 HTTP 200 검증 완료)
* 공통 헤더: `X-NCP-APIGW-API-KEY-ID` (Client ID 10자리), `X-NCP-APIGW-API-KEY` (Client Secret 40자리)
* **블로그 검색:** `GET https://naverapihub.apigw.ntruss.com/search/v1/blog`
* **검색어 트렌드:** `POST https://naverapihub.apigw.ntruss.com/search-trend/v1/search` (`Content-Type: application/json`)
* **쇼핑 인사이트:** `POST https://naverapihub.apigw.ntruss.com/shopping/v1/category/keywords` 및 `/category/keyword/{device|gender|age}`

### 환경 변수 키 목록 (로컬 `.env` / 클라우드 `st.secrets` 공용 — 실제 값은 별도 관리)
* 네이버: `NAVER_AD_CUSTOMER_ID`, `NAVER_AD_ACCESS_LICENSE`, `NAVER_AD_SECRET_KEY`, `NCP_CLIENT_ID`, `NCP_CLIENT_SECRET`, `NCP_BLOG_SEARCH_URL`
* 구글 (선택): `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `SERPER_API_KEY`
* 클라우드 보안 (선택): `APP_PASSWORD`

---

## 4. 일상 사용 및 업데이트 방법

* **PC 실행:** 바탕화면의 **`나만의 키워드 분석기`** 아이콘 더블클릭 (VSCode·검은 창 없이 브라우저 바로 열림)
* **PC 종료:** 앱 왼쪽 사이드바 맨 아래 **「프로그램 종료」** 버튼 클릭 후 브라우저 탭 닫기
* **모바일 사용:** Streamlit Cloud 배포 주소(`https://...streamlit.app`)를 스마트폰 홈 화면에 추가해 24시간 사용
* **기능 수정 후 모바일 반영:** `C:\Users\TAK\Desktop\MyApps\my-keyword-tool\모바일_업데이트.bat` 더블클릭 → GitHub 푸시 후 10~30초 내 모바일 자동 업데이트

---

## 5. 추후 확인·선택 작업 (남은 소소한 정리)

1. **바탕화면 예전 폴더 삭제:** 새 위치(`MyApps\my-keyword-tool`) 실행 확인 후 예전 `C:\Users\TAK\Desktop\my-keyword-tool` 폴더 삭제
2. **최근 추가 파일 GitHub 동기화:** `모바일_업데이트.bat`을 한 번 실행해 `모바일_업데이트.bat`, 수정된 `DEPLOY_MOBILE.md`, `HANDOVER.md`를 GitHub에 반영
3. **구글 유료/체험 API 키 연동 (필요 시):** Serper.dev(무료 2,500회) 또는 DataForSEO(무료 \$1 체험) 키를 발급받아 로컬 사이드바 및 Streamlit Cloud `Secrets`에 입력하면 구글 탭 전체 기능 즉시 활성화
