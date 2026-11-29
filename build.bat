@echo off
rem Builds dist\PhoneRemote.exe - one file, no console window, nothing else needed to run it.
rem Run start.bat (or "start.bat --no-run") once first, so that .venv exists.

cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call start.bat --no-run
if not exist ".venv\Scripts\python.exe" exit /b 1

.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller==6.22.3 || exit /b 1

.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name PhoneRemote ^
    --add-data "index.html;." ^
    app.py || exit /b 1

echo.
echo Done: dist\PhoneRemote.exe
