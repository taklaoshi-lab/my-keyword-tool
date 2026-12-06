@echo off
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" if exist "%~dp0launcher.pyw" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0launcher.pyw"
    exit /b 0
)

chcp 65001 > nul
echo ==========================================
echo   나만의 키워드 분석기 실행 준비 중...
echo ==========================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [오류] Python이 설치되어 있지 않거나 PATH에 등록되지 않았습니다.
    pause
    exit /b 1
)

if not exist ".venv" (
    echo [1/2] 최초 실행입니다. 가상환경을 만들고 필수 패키지를 설치합니다...
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip >nul 2>nul
    pip install -r requirements.txt
)

if exist "%~dp0.venv\Scripts\pythonw.exe" if exist "%~dp0launcher.pyw" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0launcher.pyw"
    exit /b 0
)

call .venv\Scripts\activate.bat
echo [2/2] 브라우저에서 키워드 분석기를 실행합니다...
echo (종료하려면 이 검은 창을 닫으세요)
streamlit run app.py
pause
