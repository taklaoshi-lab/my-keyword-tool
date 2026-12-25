"""Create a Windows Desktop shortcut with custom icon for Naver Keyword Tool.

Uses UTF-16LE Base64 (-EncodedCommand) to eliminate CP949 Korean encoding issues
in cmd.exe, and points the shortcut directly to pythonw.exe + launcher.pyw so
double-clicking the Desktop icon opens cleanly without a black console window.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def create_desktop_shortcut(shortcut_name: str = "네이버 키워드 분석기") -> str:
    pythonw = os.path.join(PROJECT_DIR, "python_runtime", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = os.path.join(PROJECT_DIR, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable

    launcher = os.path.join(PROJECT_DIR, "launcher.pyw")
    icon_path = os.path.join(PROJECT_DIR, "app_icon.ico")

    if os.path.exists(launcher):
        target_path = pythonw
        arguments = f'"{launcher}"'
    else:
        target_path = os.path.join(PROJECT_DIR, "1_키워드분석기_실행.bat")
        arguments = ""

    ps_lines = [
        "$ErrorActionPreference = 'Stop'",
        "$ws = New-Object -ComObject WScript.Shell",
        "$desktop = [Environment]::GetFolderPath('Desktop')",
        f"$lnkPath = Join-Path $desktop '{_ps_quote(shortcut_name)}.lnk'",
        "$sc = $ws.CreateShortcut($lnkPath)",
        f"$sc.TargetPath = '{_ps_quote(target_path)}'",
        f"$sc.Arguments = '{_ps_quote(arguments)}'",
        f"$sc.WorkingDirectory = '{_ps_quote(PROJECT_DIR)}'",
        "$sc.WindowStyle = 1",
    ]
    if os.path.exists(icon_path):
        ps_lines.append(f"$sc.IconLocation = '{_ps_quote(icon_path)},0'")
    ps_lines.append("$sc.Save()")
    ps_lines.append("Write-Output $lnkPath")

    ps_script = "\n".join(ps_lines)
    encoded_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")

    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "PowerShell shortcut error")

    lnk_path = res.stdout.strip().splitlines()[-1].strip()
    if not lnk_path or not os.path.exists(lnk_path):
        raise RuntimeError(f"바로가기 파일이 생성되지 않았습니다: {lnk_path}")
    return lnk_path


def main() -> int:
    try:
        lnk_path = create_desktop_shortcut()
    except Exception as exc:
        print("[오류] 바탕화면 바로가기 생성에 실패했습니다.")
        print(f"원인: {exc}")
        return 1

    print("==================================================")
    print("  바탕화면에 '네이버 키워드 분석기' 아이콘을 만들었습니다!")
    print("==================================================")
    print(f"위치: {lnk_path}")
    print("\n앞으로는 폴더를 열지 않고 바탕화면 아이콘만 더블클릭하시면 됩니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
