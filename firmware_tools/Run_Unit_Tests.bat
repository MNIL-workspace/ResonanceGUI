@echo off
rem Unit tests only (fake board, no serial port is opened).
cd /d "%~dp0.."
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -m unittest test_valve_control -v > "%~dp0firmware_check\unit_tests_log.txt" 2>&1
timeout /t 2 >nul
