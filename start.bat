@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 main.py
    goto done
)
where python >nul 2>nul
if not errorlevel 1 (
    python main.py
    goto done
)
echo Python 3 is required. Install Python 3.
pause
exit /b 1
:done
if errorlevel 1 pause
