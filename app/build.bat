@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 'Python 3.11 or newer is needed.')"
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --icon terndeck.ico --add-data "ui;ui" --name TernDeck app.py
if errorlevel 1 goto fail
echo.
echo Done: dist\TernDeck.exe
pause
exit /b 0
:fail
echo.
echo Build failed. Read the error above.
pause
exit /b 1
