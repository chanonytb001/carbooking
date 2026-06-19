@echo off
setlocal
cd /d "%~dp0"

set FLASK_HOST=0.0.0.0
set FLASK_PORT=5002

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" app.py initdb
".venv\Scripts\python.exe" -m waitress --listen=0.0.0.0:5002 --threads=8 app:app
