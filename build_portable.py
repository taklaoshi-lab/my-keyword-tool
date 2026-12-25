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

COPY_ROOT_FILES = [
    "app.py",
    "launcher.pyw",
    "requirements.txt",
    ".env.example",
    "API_키_5분_발급가이드.html",
]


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
    print(f"[4/5] 앱 소스 및 5분 발급 가이드 복사 중 (edition={edition}, 개인 키·로그 제외)...")
    for rel in COPY_ROOT_FILES:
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

    # Pure ASCII CRLF launcher batch file (zero Korean encoding bugs in cmd.exe)
    _write_crlf(
        os.path.join(bundle_dir, "Start_KeywordTool.bat"),
        """@echo off
cd /d "%~dp0"
start "" "%~dp0python_runtime\\pythonw.exe" "%~dp0launcher.pyw"
exit /b 0
""",
    )

    # Also provide a simple debug console launcher in case a user needs error logs
    _write_crlf(
        os.path.join(bundle_dir, "Start_KeywordTool_Console.bat"),
        """@echo off
cd /d "%~dp0"
"%~dp0python_runtime\\python.exe" -m streamlit run "%~dp0app.py" --server.port=8501 --browser.gatherUsageStats=false
pause
""",
    )

    # Create README_처음실행.txt (UTF-8 with BOM for Windows Notepad)
    title_line = (
        "  네이버 키워드 분석기 (Naver Lite 공유 에디션)"
        if edition == "lite"
        else "  나만의 키워드 분석기 (Portable Edition)"
    )
    extra_note = (
        "4. 추후 업데이트 방법:\r\n"
        "   * 새 버전을 받으시면 기존 폴더에 덮어쓰기 하셔도\r\n"
        "     본인 API 키(.env)와 조사 기록(data 폴더)은 그대로 유지됩니다.\r\n"
        if edition == "lite"
        else ""
    )
    readme_txt = (
        "==================================================\r\n"
        f"{title_line}\r\n"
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
        "   * 조회한 키워드 기록은 data/keyword_history.db 에 영구 저장됩니다.\r\n\r\n"
        f"{extra_note}"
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
    bundle_dir = os.path.join(RELEASE_DIR, bundle_name)
    zip_path = os.path.join(RELEASE_DIR, f"{bundle_name}.zip")

    print("==================================================")
    print(f"  나만의 키워드 분석기 — 포터블 PC 배포판 생성기 ({edition.upper()})")
    print("==================================================")
    os.makedirs(RELEASE_DIR, exist_ok=True)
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
