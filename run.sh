#!/usr/bin/env bash
# Запуск LogSense на macOS / Linux: створює віртуальне середовище, встановлює залежності і стартує сервер.
set -e
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt
echo "Відкрийте у браузері: http://127.0.0.1:8000"
exec uvicorn app.api.main:app --host 127.0.0.1 --port 8000 --reload
