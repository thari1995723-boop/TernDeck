@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 'Python 3.11 or newer is needed.')"
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
rem Keyless web search (optional): the build still works without it.
set EXTRA=
.venv\Scripts\python.exe -m pip install ddgs
if errorlevel 1 (echo Keyless search library not installed. The app still works, search needs an API key.) else set EXTRA=--collect-all ddgs
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --icon terndeck.ico --add-data "ui;ui" %EXTRA% --name TernDeck app.py
if errorlevel 1 (
  if exist dist\TernDeck.exe (
    echo.
    echo PyInstaller stopped at its last step. Finishing the exe with our own script...
    .venv\Scripts\python.exe finish_exe.py dist\TernDeck.exe
    if errorlevel 1 goto fail
  ) else goto fail
)
echo.
echo Building TernDeckMCP.exe (console MCP server)...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --console --icon terndeck.ico --name TernDeckMCP mcp_app.py
if errorlevel 1 (
  if exist dist\TernDeckMCP.exe (
    echo.
    echo PyInstaller stopped at its last step. Finishing the MCP exe with our own script...
    .venv\Scripts\python.exe finish_exe.py dist\TernDeckMCP.exe
    if errorlevel 1 goto fail
  ) else goto fail
)
echo.
echo Done: dist\TernDeck.exe and dist\TernDeckMCP.exe
pause
exit /b 0
:fail
echo.
echo Build failed. Read the error above.
pause
exit /b 1
