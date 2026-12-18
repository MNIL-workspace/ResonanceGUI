@echo off
cd /d "%~dp0"
set "PY=python"
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
"%PY%" -I "%~dp0channel_scan.py"
echo.
echo Done. Window closes in 15 s.
timeout /t 15 >nul
