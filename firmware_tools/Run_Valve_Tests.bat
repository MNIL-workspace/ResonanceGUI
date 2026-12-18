@echo off
cd /d "%~dp0.."
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
set "LOG=%~dp0firmware_check\valve_tests_log.txt"
echo ==== unit tests ==== > "%LOG%"
"%PY%" -m unittest test_valve_control -v >> "%LOG%" 2>&1
echo ==== live worker check (COM3) ==== >> "%LOG%"
"%PY%" -I "%~dp0live_worker_check.py" >> "%LOG%" 2>&1
echo DONE>> "%LOG%"
timeout /t 2 >nul
