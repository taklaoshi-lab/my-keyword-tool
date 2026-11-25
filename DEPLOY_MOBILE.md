# 핸드폰에서 24시간 쓰기 — Streamlit Community Cloud 무료 배포 가이드

집 PC가 꺼져 있어도 밖에서 LTE/5G로 내 핸드폰에서 키워드 분석기를 사용할 수 있도록 **Streamlit Community Cloud(무료)**에 배포하는 순서입니다.

> **보안 주의:** `.env` 파일은 절대 GitHub에 올리지 마세요! (`.gitignore`가 자동 차단해 줍니다.) API 키는 4단계의 Streamlit Cloud `Secrets`에만 안전하게 입력합니다.

---

## 1단계: GitHub에 비공개(Private) 저장소 만들기

1. [https://github.com](https://github.com) 접속 후 무료 가입/로그인
2. 오른쪽 위 **`+` → `New repository`** 클릭
3. 설정:
   * **Repository name:** `my-keyword-tool`
   * **Visibility:** 반드시 **`Private` (비공개)** 선택!
4. **`Create repository`** 클릭

---

## 2단계: 내 PC 프로젝트 파일 올리기

### 방법 A (터미널로 한 번에 올리기 — 추천)
프로젝트 폴더(`C:\Users\TAK\Desktop\MyApps\my-keyword-tool`)에서 PowerShell을 열고 아래 명령어를 순서대로 입력합니다. (`.gitignore` 덕분에 `.env`와 `.venv`는 자동으로 제외됩니다.)

```powershell
cd C:\Users\TAK\Desktop\MyApps\my-keyword-tool
git init
git add .
git status
# ↑ 목록에 .env 와 .venv 가 없는지 꼭 확인하세요!
git commit -m "Initial keyword analyzer"
git branch -M main
git remote add origin https://github.com/내깃허브아이디/my-keyword-tool.git
git push -u origin main
```

### 방법 B (웹에서 직접 업로드할 때)
GitHub 저장소의 **`uploading an existing file`**을 사용할 경우, **반드시 아래 파일/폴더만** 올리세요 (`.env`, `.venv`, `launcher.log` 절대 제외!):
* `app.py`
* `requirements.txt`
* `.gitignore`
* `.streamlit/config.toml`
* `services/` 폴더 전체

---

## 3단계: Streamlit Community Cloud 무료 배포

1. [https://share.streamlit.io](https://share.streamlit.io) 접속 → **Continue with GitHub** 로그인
2. 오른쪽 위 **`Create app`** → **`Deploy a public app from GitHub`** (또는 `Yup, I have an app`) 선택
3. 설정:
   * **Repository:** `내깃허브아이디/my-keyword-tool`
   * **Branch:** `main`
   * **Main file path:** `app.py`
   * **App URL:** 원하는 주소 입력 (예: `my-keyword-analyzer-xxxx.streamlit.app`)
4. **`Advanced settings...`** 클릭 → 아래 **4단계 Secrets** 입력 후 **`Deploy!`** 클릭!

---

## 4단계: API 키 & 나만의 접속 비밀번호 (`Secrets`) 입력

Streamlit Cloud의 **`App Settings > Secrets`** 칸에 아래 형식을 복사해 넣고, 내 PC `.env` 파일의 실제 키 값과 **원하는 접속 비밀번호(`APP_PASSWORD`)**를 채워 저장합니다.

```toml
# 나만 접속할 수 있는 비밀번호 (원하는 비밀번호로 설정)
APP_PASSWORD = "여기에_원하는_접속비밀번호"

# 네이버 검색광고 API
NAVER_AD_CUSTOMER_ID = "내_CUSTOMER_ID"
NAVER_AD_ACCESS_LICENSE = "내_ACCESS_LICENSE"
NAVER_AD_SECRET_KEY = "내_SECRET_KEY"

# NCP NAVER API HUB (블로그 검색 & Data Lab)
NCP_CLIENT_ID = "내_NCP_CLIENT_ID"
NCP_CLIENT_SECRET = "내_NCP_CLIENT_SECRET"
NCP_BLOG_SEARCH_URL = "https://naverapihub.apigw.ntruss.com/search/v1/blog"

# (선택) 구글 API 키 — 나중에 발급받으면 여기에 추가
# DATAFORSEO_LOGIN = ""
# DATAFORSEO_PASSWORD = ""
# SERPER_API_KEY = ""
```

> **추가 보안 팁:** Streamlit Cloud의 `Settings > Sharing`에서 **`Only specific people can view this app`**(비공개 공유)을 선택하면 내 Google/GitHub 계정으로만 열리게 이중 보호할 수도 있습니다.

---

## 5단계: 핸드폰 홈 화면에 앱처럼 추가하기

배포 완료 후 생성된 주소(`https://...streamlit.app`)를 핸드폰 브라우저로 열고:

* **아이폰 (Safari):** 하단 **공유 버튼(□↑)** → **「홈 화면에 추가」** → 이름 `키워드 분석기` 입력 후 추가
* **안드로이드 (Chrome):** 오른쪽 위 **`⋮` 메뉴** → **「홈 화면에 추가」** (또는 `앱 설치`)

이제 집 PC가 꺼져 있어도 밖에서 아이콘 한 번만 누르면 바로 키워드 분석기를 쓰실 수 있습니다!
