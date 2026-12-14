@echo off
REM AKROH PIM starten op Windows
cd /d "%~dp0"
echo.
echo   AKROH PIM wordt gestart...
echo   Open straks je browser op:  http://localhost:5000
echo   Sluit dit venster om te stoppen.
echo.

REM Probeer eerst 'python', anders 'py'
python --version >nul 2>&1
if %errorlevel%==0 (
    python app.py
) else (
    py app.py
)
pause
