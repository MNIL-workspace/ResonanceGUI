@echo off
setlocal enabledelayedexpansion
rem Compiles firmware_tools\valve_only and uploads it to the Uno on COM3, then runs a check.
cd /d "%~dp0"
set "LOG=%~dp0firmware_check\upload_log.txt"
echo ==== %date% %time% ==== > "%LOG%"
set "CLI="
for /f "delims=" %%F in ('dir /s /b "%ProgramFiles%\Arduino IDE\arduino-cli.exe" 2^>nul') do set "CLI=%%F"
echo CLI=!CLI!>> "%LOG%"
if not defined CLI (echo arduino-cli not found>> "%LOG%" & goto :done)
set "WORK=%TEMP%\valve_only"
if exist "%WORK%" rmdir /s /q "%WORK%"
mkdir "%WORK%"
copy /y "%~dp0valve_only\valve_only.ino" "%WORK%\valve_only.ino" >> "%LOG%"
"!CLI!" core list >> "%LOG%" 2>&1
"!CLI!" compile --fqbn arduino:avr:uno "%WORK%" >> "%LOG%" 2>&1
if errorlevel 1 (echo COMPILE FAILED>> "%LOG%" & goto :done)
"!CLI!" upload --fqbn arduino:avr:uno -p COM3 "%WORK%" >> "%LOG%" 2>&1
if errorlevel 1 (echo UPLOAD FAILED>> "%LOG%" & goto :done)
echo UPLOAD OK>> "%LOG%"
set "PY=python"
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
"%PY%" -I "%~dp0check_valve_only.py" >> "%LOG%" 2>&1
:done
echo DONE>> "%LOG%"
timeout /t 3 >nul
