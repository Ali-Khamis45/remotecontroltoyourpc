@echo off
rem Runs Phone Remote from source. Double-click it.
rem   1. finds Python 3.10 or newer (installs it with winget if it is missing)
rem   2. makes a private environment in .venv (first run only)
rem   3. installs what requirements.txt lists (only if something is missing)
rem   4. starts the app
rem "start.bat --no-run" does steps 1-3 and stops.

setlocal EnableExtensions
cd /d "%~dp0"
title Phone Remote

call :find_python
if defined PY goto have_python

echo Python 3.10 or newer is needed, and it was not found on this PC.
echo.
where winget >nul 2>nul
if errorlevel 1 goto no_winget

echo Installing Python 3.12 with winget. This can take a few minutes.
echo.
winget install --exact --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
echo.
echo Python was installed, but this window cannot see it yet.
echo Close this window and double-click start.bat again.
goto failed

:no_winget
echo Opening the Python download page in your browser.
echo Install Python, tick "Add python.exe to PATH" in the installer,
echo then double-click start.bat again.
start "" "https://www.python.org/downloads/windows/"
goto failed

:have_python
rem An environment left over from a Python that has since been removed is useless.
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul || rmdir /s /q ".venv"

if exist ".venv\Scripts\python.exe" goto have_venv
echo Setting up. This happens on the first run only.
%PY% -m venv .venv
if errorlevel 1 goto failed

:have_venv
".venv\Scripts\python.exe" tools\deps_ok.py >nul 2>nul
if not errorlevel 1 goto ready
echo Installing what Phone Remote needs. This can take a minute or two.
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed

:ready
if /i "%~1"=="--no-run" echo Ready. Run start.bat to start Phone Remote.& exit /b 0

echo Starting Phone Remote. Its window opens in a moment.
echo Keep this window open while you use it. Closing either window stops it.
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Phone Remote did not start. The messages above say why.
pause
exit /b 1


rem ---- Sets PY to a command that runs Python 3.10+, or leaves it empty. ----
:find_python
set "PY="
for %%C in ("py -3" "python" "python3") do call :try_python %%C
if defined PY exit /b 0
rem Just installed by winget: not on the PATH of this window yet.
for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do call :try_python "%%D\python.exe" keep_quotes
exit /b 0

:try_python
if defined PY exit /b 0
if "%~2"=="keep_quotes" goto try_path
%~1 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0
:try_path
if not exist "%~1" exit /b 0
"%~1" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set PY="%~1"
exit /b 0
