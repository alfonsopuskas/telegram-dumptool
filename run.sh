#!/bin/bash
# Telegram DumpTool - Run Script

# Загружаем переменные из .env
if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

# Активируем venv и запускаем
source .venv/bin/activate
python tg_audit.py
