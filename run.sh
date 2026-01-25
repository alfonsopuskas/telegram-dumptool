#!/bin/bash
# Telegram DumpTool - Run Script

# Загружаем переменные из .env
if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

# Запускаем через uv
uv run python tg_audit.py
