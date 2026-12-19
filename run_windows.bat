@echo off
setlocal
cd /d "%~dp0"
py -3.12 --version >nul 2>&1
if errorlevel 1 (
  echo Python 3.12 was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/ and enable the Python launcher.
  pause
  exit /b 1
)
if not exist .venv312 py -3.12 -m venv .venv312
call .venv312\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if not exist .env copy .env.example .env
python -m streamlit run app.py
pause
