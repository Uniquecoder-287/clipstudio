@echo off
cd /d "%~dp0"
title ClipCut
where python >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ ^(tick "Add to PATH"^) & pause & exit /b)
if not exist .venv (
  echo First run: setting up, this takes a minute...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -q --upgrade pip
python -m pip install -q --upgrade -r requirements.txt
python app.py
pause
