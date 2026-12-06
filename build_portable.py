"""Build a clean, self-contained Windows Portable ZIP for MyKeywordTool.

No Python installation required on the target Windows PC.
Strictly excludes personal `.env`, `secrets.toml`, `.git`, and `data/keyword_history.db`.
"""

from __future__ import annotations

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


def _build_embedded_python(runtime_dir: str) -> None:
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


def _copy_app_files(bundle_dir: str) -> None:
    print("[4/5] 앱 소스 및 5분 발급 가이드 복사 중 (개인 키·로그 제외)...")
    for rel in COPY_ROOT_FILES:
        src = os.path.join(PROJECT_DIR, rel)
        if not os.path.exists(src):
            raise FileNotFoundError(f"필수 배포 파일이 없습니다: {src}")
        shutil.copy2(src, os.path.join(bundle_dir, rel))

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

    # Create README_START.txt (UTF-8 with BOM for Windows Notepad)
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


def main() -> None:
    print("==================================================")
    print("  나만의 키워드 분석기 — 포터블 PC 배포판 생성기")
    print("==================================================")
    os.makedirs(RELEASE_DIR, exist_ok=True)
    if os.path.exists(BUNDLE_DIR):
        shutil.rmtree(BUNDLE_DIR)
    os.makedirs(BUNDLE_DIR, exist_ok=True)

    runtime_dir = os.path.join(BUNDLE_DIR, "python_runtime")
    _build_embedded_python(runtime_dir)
    _copy_app_files(BUNDLE_DIR)
    _security_audit(BUNDLE_DIR)
    _pack_zip(BUNDLE_DIR, ZIP_PATH)


if __name__ == "__main__":
    main()
