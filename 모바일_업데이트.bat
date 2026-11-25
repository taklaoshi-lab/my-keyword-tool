@echo off
chcp 65001 > nul
cd /d "%~dp0"
".venv\Scripts\python.exe" "update_mobile.py"
echo.
pause
