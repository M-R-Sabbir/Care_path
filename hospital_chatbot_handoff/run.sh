#!/bin/sh
# Start the dev server: sh run.sh  then open http://127.0.0.1:8000
cd "$(dirname "$0")"
. ~/.config/hospital_chatbot/env
LC_ALL=en_US.UTF-8 brew services run postgresql@18 >/dev/null
brew services run ollama >/dev/null
exec venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
