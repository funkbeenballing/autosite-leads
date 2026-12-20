@echo off
rem Opens the AutoSite Leads app. Double-click this file, or use the
rem desktop shortcut made by ".venv\Scripts\python -m autosite shortcut".
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m autosite app
    goto :eof
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw -m autosite app
    goto :eof
)
where py >nul 2>nul
if %errorlevel%==0 (
    start "" py -3w -m autosite app
    goto :eof
)
echo AutoSite is not set up yet. Install Python 3.12+ from python.org, then
echo follow "One-time setup" in README.md (py -m venv .venv, then
echo .venv\Scripts\python -m pip install -e ".[dev]").
pause
