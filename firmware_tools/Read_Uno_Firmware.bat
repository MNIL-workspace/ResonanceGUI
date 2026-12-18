@echo off
setlocal enabledelayedexpansion
rem READ-ONLY: copies the Arduino Uno flash on COM3 to firmware_check\ (no write, no erase)
cd /d "%~dp0"
set "OUT=%~dp0firmware_check"
if not exist "%OUT%" mkdir "%OUT%"
set "LOG=%OUT%\read_log.txt"
set "HEX=%OUT%\uno_flash_backup.hex"
set "PORT=COM3"
echo ==== %date% %time% ==== > "%LOG%"
set "AVRDUDE="
set "CONF="
for /f "delims=" %%F in ('dir /s /b "%LOCALAPPDATA%\Arduino15\packages\arduino\tools\avrdude\avrdude.exe" 2^>nul') do set "AVRDUDE=%%F"
for /f "delims=" %%F in ('dir /s /b "%LOCALAPPDATA%\Arduino15\packages\arduino\tools\avrdude\avrdude.conf" 2^>nul') do set "CONF=%%F"
echo AVRDUDE=!AVRDUDE!>> "%LOG%"
echo CONF=!CONF!>> "%LOG%"
if not defined AVRDUDE goto :nodude
set "CARG="
if defined CONF set CARG=-C "!CONF!"
pushd "%OUT%"
for %%B in (115200 57600) do (
  echo ---- baud %%B ---->> "%LOG%"
  "!AVRDUDE!" !CARG! -v -p atmega328p -c arduino -P %PORT% -b %%B -U flash:r:uno_flash_backup.hex:i >> "%LOG%" 2>&1
  if not errorlevel 1 (popd & goto :scan)
)
popd
goto :done
:nodude
echo avrdude not found>> "%LOG%"
goto :done
:scan
set "PY=python"
if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
"%PY%" -I "%~dp0firmware_strings.py" "!HEX!" > "%OUT%\strings.txt" 2>&1
:done
echo DONE>> "%LOG%"
echo Done. See firmware_check folder. Closing in 5 s.
timeout /t 5 >nul
