@echo off
rem The Casting Couch on Windows: first run makes a private Python environment (app\.venv) and installs PyQt6.
rem Needs Python 3.10+ (python.org, tick "Add to PATH") and the Codex CLI (npm install -g @openai/codex, then: codex login).
cd /d "%~dp0app"
if not exist ".venv\Scripts\pythonw.exe" (
  echo First run: setting up Python environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if errorlevel 1 ( echo Python 3 not found. Install it from python.org and tick "Add python.exe to PATH". & pause & exit /b 1 )
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
  if errorlevel 1 ( echo Installing PyQt6 failed. & pause & exit /b 1 )
)
where codex >nul 2>nul || echo WARNING: Codex CLI not found. Install Node.js, then run: npm install -g @openai/codex  and  codex login
start "" ".venv\Scripts\pythonw.exe" casting_couch.py %*
