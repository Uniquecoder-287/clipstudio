#!/usr/bin/env bash
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is not installed: https://www.python.org/downloads/"; exit 1; }
if [ ! -d .venv ]; then echo "First run: setting up, this takes a minute..."; python3 -m venv .venv; fi
source .venv/bin/activate
python -m pip install -q --upgrade pip
python -m pip install -q --upgrade -r requirements.txt
python app.py
