import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = 8501
APP_URL = f"http://localhost:{PORT}"
HEALTH_URL = f"http://127.0.0.1:{PORT}/_stcore/health"
PYTHONW_EXE = os.path.join(PROJECT_DIR, ".venv", "Scripts", "pythonw.exe")
APP_PATH = os.path.join(PROJECT_DIR, "app.py")
LOG_PATH = os.path.join(PROJECT_DIR, "launcher.log")


def is_server_running() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.0) as resp:
            return resp.status == 200 and resp.read().decode("utf-8", errors="ignore").strip() == "ok"
    except Exception:
        return False


def main() -> None:
    if is_server_running():
        webbrowser.open(APP_URL)
        return

    python_bin = PYTHONW_EXE if os.path.exists(PYTHONW_EXE) else sys.executable
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    with open(LOG_PATH, "w", encoding="utf-8") as log_file:
        subprocess.Popen(
            [
                python_bin,
                "-m",
                "streamlit",
                "run",
                APP_PATH,
                f"--server.port={PORT}",
                "--server.headless=true",
                "--browser.gatherUsageStats=false",
            ],
            cwd=PROJECT_DIR,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )

    for _ in range(40):
        if is_server_running():
            break
        time.sleep(0.5)

    webbrowser.open(APP_URL)


if __name__ == "__main__":
    main()
