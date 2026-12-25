@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "publish_public.py"
) else (
    python "publish_public.py"
)
echo.
pause
