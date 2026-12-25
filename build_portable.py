"""Build a clean, self-contained Windows Portable ZIP for MyKeywordTool.

No Python installation required on the target Windows PC.
Strictly excludes personal `.env`, `secrets.toml`, `.git`, and `data/keyword_history.db`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
PYTHON_EMBED_VER = "3.11.9"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_EMBED_VER}/python-{PYTHON_EMBED_VER}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"

CACHE_DIR = os.path.join(PROJECT_DIR, "build", "portable_cache")
RUNTIME_CACHE_DIR = os.path.join(CACHE_DIR, f"python_runtime_{PYTHON_EMBED_VER}")
RELEASE_DIR = os.path.join(PROJECT_DIR, "release")
BUNDLE_NAME = "MyKeywordTool_Portable"
BUNDLE_DIR = os.path.join(RELEASE_DIR, BUNDLE_NAME)
ZIP_PATH = os.path.join(RELEASE_DIR, f"{BUNDLE_NAME}.zip")

FORBIDDEN_FILES = {
    ".env",
    "secrets.toml",
    "keyword_history.db",
    "launcher.log",
}

COPY_ROOT_FILES_PRO = [
    "app.py",
    "launcher.pyw",
    "loading.html",
    "create_shortcut.py",
    "app_icon.ico",
    "requirements.txt",
    ".env.example",
    "API_키_5분_발급가이드.html",
]

COPY_ROOT_FILES_LITE = [
    "app.py",
    "launcher.pyw",
    "loading.html",
    "create_shortcut.py",
    "app_icon.ico",
    "requirements.txt",
    ".env.example",
]

LITE_ASIDE_PROMPT_TEXT = """나는 컴퓨터가 익숙하지 않고, 네이버 검색광고와 네이버 클라우드(NCP)에도 아직 가입이 안 되어 있을 수 있어.
옆에서 친절하게 안내하면서 '네이버 키워드 분석기'용 무료 API 키 2종을 발급받고,
키워드 분석기 화면에 자동으로 입력·저장·연결 테스트까지 끝내 줘.

[중요 규칙]
- 비밀번호 입력, 휴대폰 본인인증, 2단계 인증, 캡차, 약관 동의, 결제수단 등록 화면이 나오면
  절대 임의로 진행하지 말고 그 화면에서 멈춰 줘.
- 멈출 때는 내가 헷갈리지 않게 "지금 화면에서 무엇을 누르면 되는지" 쉬운 한국어 2~3줄로 설명해 주고,
  내가 "완료"라고 말하면 다음 단계를 이어서 진행해 줘.
- 키 값을 옮길 때 항목명('액세스 라이선스', '비밀키', 'CUSTOMER_ID' 등)이 섞이지 않도록 순수 키 값만 입력해 줘.

[1단계: 네이버 검색광고 가입 및 API 발급 (무료 · 카드 불필요 · 약 2분)]
1. 새 탭에서 https://searchad.naver.com 을 열어 줘.
2. 아직 회원가입이 안 되어 있다면 회원가입 화면으로 이동한 뒤 멈추고 이렇게 안내해 줘:
   - "사업자가 없어도 '개인(비사업자)'으로 무료 가입할 수 있습니다. 광고비 충전은 절대 하지 마시고 가입만 완료한 뒤 '완료'라고 말씀해 주세요."
3. 가입/로그인이 완료되면 [광고시스템] → 상단 [도구] → [API 사용 관리]로 이동해 줘.
4. 아직 발급 전이라면 이용약관 동의 화면에서 멈춰 내가 동의·신청하도록 안내해 줘.
5. 발급된 화면에서 항목명 제외, 순수 값 3개만 정확히 확인해 줘:
   - CUSTOMER_ID (숫자만)
   - 액세스 라이선스 (ACCESS_LICENSE)
   - 비밀키 (SECRET_KEY)

[2단계: 네이버 클라우드 플랫폼(NCP) 가입 및 NAVER API HUB 발급 (무료 · 약 3분)]
1. 새 탭에서 https://console.ncloud.com 을 열어 줘.
2. 로그인이나 신규 회원가입/결제수단 등록이 필요하면 멈추고 이렇게 안내해 줘:
   - "네이버 클라우드 가입 시 본인확인용 카드 등록이 필요하지만, 우리가 쓰는 검색·트렌드 API는 무료 한도 내에서 0원입니다. 가입·본인인증·카드 등록을 마친 뒤 '완료'라고 말씀해 주세요."
3. ★ 중요: 콘솔 좌측 메뉴에서 비슷한 이름인 'AI·NAVER API'에 절대 들어가지 말고,
   반드시 [All Services] → [Application Services] → [NAVER API HUB] → [Application]으로 이동해 줘.
4. 약관 동의가 필요하면 멈춰서 나에게 요청해 줘.
5. 기존 키워드 분석용 앱이 있으면 그대로 쓰고, 없으면 [Application 등록]을 눌러 아래대로 생성해 줘:
   - Application 이름: my-keyword-tool
   - 선택할 API: [검색] 블로그, 카페글 / [데이터랩] 검색어 트렌드, 쇼핑인사이트
6. 생성된 Application의 [인증 정보]를 열어 Client ID(영문+숫자 10자리)와 Client Secret(40자리)을 확인해 줘.

[3단계: 키워드 분석기 자동 입력 · 저장 · 검증]
1. 현재 Aside 브라우저에 키워드 분석기 탭(http://localhost:8501)이 열려 있지 않다면,
   새 탭으로 http://localhost:8501 을 직접 열어 줘. (다른 브라우저에 열려 있어도 이 주소로 바로 열려.)
2. 왼쪽 사이드바의 [네이버 API 키 설정]을 열어 위 5개 순수 키 값을 각 칸에 정확히 입력해 줘.
   (NCP 블로그 검색 URL은 기본값 그대로 유지)
3. 입력칸 바로 아래의 [네이버 API 키 저장하기] 버튼을 클릭하고, "5개 키가 모두 저장되었습니다" 메시지가 뜨는지 확인해 줘.
4. 페이지를 한 번 새로고침(F5)해서 사이드바가 '네이버 준비됨' 초록 배지로 유지되는지 확인해 줘.
5. 사이드바 [API 연결 테스트]를 열어 아래 2개 버튼을 모두 눌러 성공을 확인해 줘:
   - [네이버 검색광고 API 테스트] → 성공 확인
   - [NCP 블로그 API 테스트] → 성공 확인
6. 마지막으로 채팅창에는 비밀키 원문을 절대 노출하지 말고, 2가지 API 연결 테스트 성공 여부만 깔끔하게 알려 줘.
"""


def _download_cached(url: str, filename: str) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    dest = os.path.join(CACHE_DIR, filename)
    if not os.path.exists(dest) or os.path.getsize(dest) == 0:
        print(f"[다운로드] {url}")
        urllib.request.urlretrieve(url, dest)
    else:
        print(f"[캐시 사용] {filename}")
    return dest


def _write_crlf(path: str, content: str) -> None:
    normalized = content.replace("\r\n", "\n").replace("\n", "\r\n")
    with open(path, "wb") as f:
        f.write(normalized.encode("ascii"))


def _build_embedded_python(runtime_dir: str, force_rebuild_runtime: bool = False) -> None:
    # Fast reuse of already-prepared embedded Python runtime (saves ~2 minutes on repeated Lite/Pro builds)
    reusable_sources = [
        RUNTIME_CACHE_DIR,
        os.path.join(RELEASE_DIR, "MyKeywordTool_Portable", "python_runtime"),
    ]
    if not force_rebuild_runtime:
        for src_rt in reusable_sources:
            if (
                os.path.abspath(src_rt) != os.path.abspath(runtime_dir)
                and os.path.exists(os.path.join(src_rt, "python.exe"))
                and os.path.exists(os.path.join(src_rt, "Lib", "site-packages", "streamlit"))
            ):
                print(f"[1~3/5] 캐시된 임베디드 Python 런타임 재사용 복사 중: {src_rt}")
                shutil.copytree(src_rt, runtime_dir, dirs_exist_ok=True)
                return

    embed_zip = _download_cached(PYTHON_EMBED_URL, f"python-{PYTHON_EMBED_VER}-embed-amd64.zip")
    get_pip_py = _download_cached(GET_PIP_URL, "get-pip.py")

    os.makedirs(runtime_dir, exist_ok=True)
    print("[1/5] Windows 임베디드 Python 압축 해제 중...")
    with zipfile.ZipFile(embed_zip, "r") as zf:
        zf.extractall(runtime_dir)

    # Enable site-packages and parent project directory import in python311._pth
    pth_files = [f for f in os.listdir(runtime_dir) if f.endswith("._pth")]
    if not pth_files:
        raise RuntimeError("python._pth 파일을 찾을 수 없습니다.")
    pth_path = os.path.join(runtime_dir, pth_files[0])
    with open(pth_path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]
    new_lines = []
    for line in lines:
        if line.lstrip("#").strip() == "import site":
            new_lines.append("import site")
        else:
            new_lines.append(line)
    if ".." not in new_lines:
        new_lines.insert(0, "..")
    if "Lib\\site-packages" not in new_lines:
        new_lines.append("Lib\\site-packages")
    if "import site" not in new_lines:
        new_lines.append("import site")
    with open(pth_path, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")

    python_exe = os.path.join(runtime_dir, "python.exe")
    print("[2/5] 임베디드 Python에 pip 설치 중...")
    subprocess.run(
        [python_exe, get_pip_py, "--no-warn-script-location"],
        check=True,
    )

    print("[3/5] 필수 라이브러리 설치 중 (streamlit, pandas, requests, python-dotenv)...")
    req_path = os.path.join(PROJECT_DIR, "requirements.txt")
    subprocess.run(
        [
            python_exe,
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--no-warn-script-location",
            "-r",
            req_path,
        ],
        check=True,
    )

    # Clean __pycache__ & pip cache bloat inside runtime_dir to reduce ZIP size
    for root, dirs, _files in os.walk(runtime_dir):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
            dirs.remove("__pycache__")

    # Cache the built runtime for fast future Lite/Pro builds
    if os.path.abspath(runtime_dir) != os.path.abspath(RUNTIME_CACHE_DIR):
        if os.path.exists(RUNTIME_CACHE_DIR):
            shutil.rmtree(RUNTIME_CACHE_DIR, ignore_errors=True)
        shutil.copytree(runtime_dir, RUNTIME_CACHE_DIR)


def _copy_app_files(bundle_dir: str, edition: str = "pro", lite_use_jan25: bool = False) -> None:
    print(f"[4/5] 앱 소스 복사 중 (edition={edition}, 개인 키·로그 제외)...")
    copy_list = COPY_ROOT_FILES_LITE if edition == "lite" else COPY_ROOT_FILES_PRO
    for rel in copy_list:
        src = os.path.join(PROJECT_DIR, rel)
        if not os.path.exists(src):
            raise FileNotFoundError(f"필수 배포 파일이 없습니다: {src}")
        shutil.copy2(src, os.path.join(bundle_dir, rel))

    if edition == "lite":
        # Write edition_config.json so user's .env API keys never override APP_EDITION=lite
        with open(os.path.join(bundle_dir, "edition_config.json"), "w", encoding="utf-8") as ef:
            json.dump(
                {
                    "APP_EDITION": "lite",
                    "LITE_USE_JAN25": bool(lite_use_jan25),
                },
                ef,
                ensure_ascii=False,
                indent=2,
            )
        # Provide a clean Naver-only .env.example for Lite users
        lite_env_example = (
            "# 네이버 검색광고 API (무료)\n"
            "NAVER_AD_CUSTOMER_ID=\n"
            "NAVER_AD_ACCESS_LICENSE=\n"
            "NAVER_AD_SECRET_KEY=\n\n"
            "# 네이버 클라우드 플랫폼 (NAVER API HUB - 블로그 검색)\n"
            "NCP_CLIENT_ID=\n"
            "NCP_CLIENT_SECRET=\n"
            "NCP_BLOG_SEARCH_URL=https://naverapihub.apigw.ntruss.com/search/v1/blog\n"
        )
        with open(os.path.join(bundle_dir, ".env.example"), "w", encoding="utf-8") as f:
            f.write(lite_env_example)

    # Copy .streamlit/config.toml ONLY (never secrets.toml)
    st_dst = os.path.join(bundle_dir, ".streamlit")
    os.makedirs(st_dst, exist_ok=True)
    shutil.copy2(
        os.path.join(PROJECT_DIR, ".streamlit", "config.toml"),
        os.path.join(st_dst, "config.toml"),
    )

    # Copy services/*.py cleanly
    svc_src = os.path.join(PROJECT_DIR, "services")
    svc_dst = os.path.join(bundle_dir, "services")
    os.makedirs(svc_dst, exist_ok=True)
    for fname in os.listdir(svc_src):
        if fname.endswith(".py"):
            shutil.copy2(os.path.join(svc_src, fname), os.path.join(svc_dst, fname))

    # Pure ASCII CRLF batch scripts (zero Korean encoding bugs in cmd.exe)
    launcher_bat_content = """@echo off
cd /d "%~dp0"
start "" "%~dp0python_runtime\\pythonw.exe" "%~dp0launcher.pyw"
exit /b 0
"""
    debug_bat_content = """@echo off
cd /d "%~dp0"
"%~dp0python_runtime\\python.exe" -m streamlit run "%~dp0app.py" --server.port=8501 --browser.gatherUsageStats=false
pause
"""
    shortcut_bat_content = """@echo off
cd /d "%~dp0"
"%~dp0python_runtime\\python.exe" "%~dp0create_shortcut.py"
echo.
pause
"""

    if edition == "lite":
        _write_crlf(os.path.join(bundle_dir, "1_키워드분석기_실행.bat"), launcher_bat_content)
        _write_crlf(os.path.join(bundle_dir, "2_바탕화면_바로가기_만들기.bat"), shortcut_bat_content)
        _write_crlf(os.path.join(bundle_dir, "debug_console.bat"), debug_bat_content)

        # Aside auto-setup prompt (UTF-8 with BOM for Windows Notepad)
        prompt_crlf = LITE_ASIDE_PROMPT_TEXT.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(os.path.join(bundle_dir, "3_Aside_자동세팅_프롬프트.txt"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + prompt_crlf.encode("utf-8"))

        readme_txt = (
            "==================================================\r\n"
            "  네이버 키워드 분석기 (무설치 PC 버전 · Naver Lite)\r\n"
            "==================================================\r\n\r\n"
            "[실행 방법 — 딱 3단계]\r\n"
            "1. '1_키워드분석기_실행.bat' 파일을 더블클릭하세요.\r\n"
            "   * 만약 파란색 'Windows의 PC 보호' 창이 뜨면\r\n"
            "     [추가 정보] -> [실행]을 누르시면 됩니다 (최초 1회).\r\n"
            "   * 2~5초 뒤 브라우저에 자동으로 화면이 열립니다.\r\n\r\n"
            "2. 처음 1회만 네이버 무료 API 키 세팅:\r\n"
            "   * '3_Aside_자동세팅_프롬프트.txt' 내용을 복사해\r\n"
            "     Aside 브라우저에 붙여넣으면 자동으로 발급·입력·저장해 줍니다.\r\n"
            "   * 한 번 저장하면 다음부터는 API 키를 다시 입력하지 않아도 됩니다!\r\n\r\n"
            "3. 바탕화면 아이콘 만들기 (추천):\r\n"
            "   * '2_바탕화면_바로가기_만들기.bat' 을 한 번만 더블클릭하면\r\n"
            "     바탕화면에 전용 아이콘이 생깁니다.\r\n\r\n"
            "[보안 및 업데이트 안내]\r\n"
            "- API 키는 내 PC 폴더(.env)에만, 조사 기록은 data 폴더에만 영구 보관됩니다.\r\n"
            "- 추후 새 버전을 받으시면 기존 폴더에 덮어쓰기해도 API 키와 조사 기록은 유지됩니다.\r\n"
            "- 만약 화면이 안 열리면 'debug_console.bat'으로 오류를 확인하세요.\r\n"
        )
        with open(os.path.join(bundle_dir, "0_처음사용_안내.txt"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + readme_txt.encode("utf-8"))
    else:
        _write_crlf(os.path.join(bundle_dir, "Start_KeywordTool.bat"), launcher_bat_content)
        _write_crlf(os.path.join(bundle_dir, "Start_KeywordTool_Console.bat"), debug_bat_content)
        readme_txt = (
            "==================================================\r\n"
            "  나만의 키워드 분석기 (Portable Edition)\r\n"
            "==================================================\r\n\r\n"
            "1. 처음 사용하시는 분은 먼저 아래 가이드를 열어\r\n"
            "   무료 네이버 API 키를 5분 만에 발급받아 주세요:\r\n"
            "   -> API_키_5분_발급가이드.html (더블클릭)\r\n\r\n"
            "2. 프로그램 실행 방법:\r\n"
            "   -> Start_KeywordTool.bat (더블클릭)\r\n"
            "   * 파이썬 설치가 필요 없으며 2~5초 뒤 브라우저가 열립니다.\r\n"
            "   * 만약 화면이 안 열리면 Start_KeywordTool_Console.bat 으로\r\n"
            "     오류 메시지를 확인하실 수 있습니다.\r\n\r\n"
            "3. 보안 & 기록 보관 안내:\r\n"
            "   * 입력한 API 키는 이 폴더 안의 .env 파일에만 저장됩니다.\r\n"
            "   * 조회한 키워드 기록은 data/keyword_history.db 에 영구 저장됩니다.\r\n"
        )
        with open(os.path.join(bundle_dir, "README_처음실행.txt"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + readme_txt.encode("utf-8"))


def _security_audit(bundle_dir: str) -> None:
    """Guarantee zero personal secrets or history DB leaked into the portable folder."""
    for root, _dirs, files in os.walk(bundle_dir):
        for fn in files:
            if fn.lower() in FORBIDDEN_FILES:
                raise RuntimeError(f"[보안 차단] 배포 폴더에 금지 파일이 포함되어 있습니다: {os.path.join(root, fn)}")


def _pack_zip(bundle_dir: str, zip_path: str) -> None:
    print(f"[5/5] 포터블 ZIP 압축 생성 중: {zip_path}")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    parent = os.path.dirname(bundle_dir)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _dirs, files in os.walk(bundle_dir):
            for fn in files:
                abs_path = os.path.join(root, fn)
                rel_path = os.path.relpath(abs_path, parent)
                zf.write(abs_path, rel_path)
    size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"[완료] 배포용 포터블 ZIP 생성 성공! ({size_mb:.1f} MB)")
    print(f"       경로: {zip_path}")


def build_portable(edition: str = "pro", lite_use_jan25: bool = False, force_rebuild_runtime: bool = False) -> str:
    bundle_name = "MyKeywordTool_NaverLite" if edition == "lite" else BUNDLE_NAME
    staging_root = os.path.join(PROJECT_DIR, "build", "staging")
    bundle_dir = os.path.join(staging_root, bundle_name)
    zip_path = os.path.join(RELEASE_DIR, f"{bundle_name}.zip")

    print("==================================================")
    print(f"  나만의 키워드 분석기 — 포터블 PC 배포판 생성기 ({edition.upper()})")
    print("==================================================")
    os.makedirs(RELEASE_DIR, exist_ok=True)
    os.makedirs(staging_root, exist_ok=True)
    if os.path.exists(bundle_dir):
        shutil.rmtree(bundle_dir)
    os.makedirs(bundle_dir, exist_ok=True)

    runtime_dir = os.path.join(bundle_dir, "python_runtime")
    _build_embedded_python(runtime_dir, force_rebuild_runtime=force_rebuild_runtime)
    _copy_app_files(bundle_dir, edition=edition, lite_use_jan25=lite_use_jan25)
    _security_audit(bundle_dir)
    _pack_zip(bundle_dir, zip_path)
    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Windows Portable ZIP for MyKeywordTool")
    parser.add_argument(
        "--edition",
        choices=["pro", "lite"],
        default="pro",
        help="pro: 전체 기능 (기본값) / lite: 30명 공유용 네이버 3개 탭 전용",
    )
    parser.add_argument(
        "--jan25",
        action="store_true",
        help="lite 빌드 시 1/25 대응 웹 블로그 발행량 엔진 활성화",
    )
    parser.add_argument(
        "--rebuild-runtime",
        action="store_true",
        help="캐시된 임베디드 Python 런타임을 무시하고 새로 다운로드/설치",
    )
    args = parser.parse_args()
    build_portable(
        edition=args.edition,
        lite_use_jan25=args.jan25,
        force_rebuild_runtime=args.rebuild_runtime,
    )


if __name__ == "__main__":
    main()
