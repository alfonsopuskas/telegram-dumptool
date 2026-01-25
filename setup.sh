#!/bin/bash
# Telegram DumpTool - Setup Script
# Автоматическая установка и настройка

set -e

echo "📦 Telegram DumpTool - Установка"
echo "================================"
echo ""

# Проверяем uv
if ! command -v uv &> /dev/null; then
    echo "📥 uv не найден. Устанавливаю..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # Добавляем uv в PATH для текущей сессии
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "✅ uv найден: $(uv --version)"

# Создаём виртуальное окружение и устанавливаем зависимости
echo "📁 Создаю виртуальное окружение..."
uv venv .venv

echo "📥 Устанавливаю зависимости..."
uv pip install -r requirements.txt

# Проверяем .env файл
if [ ! -f ".env" ]; then
    echo ""
    echo "⚠️  Файл .env не найден!"
    echo ""
    echo "📝 Для работы нужны Telegram API ключи."
    echo "   Получите их на: https://my.telegram.org"
    echo ""
    
    # Запрашиваем API_ID
    read -p "🔑 Введите TG_API_ID: " TG_API_ID
    
    # Запрашиваем API_HASH
    read -p "🔐 Введите TG_API_HASH: " TG_API_HASH
    
    # Создаём .env файл с введёнными данными
    cat > .env << EOF
# Telegram API credentials
# Получите на https://my.telegram.org

TG_API_ID=$TG_API_ID
TG_API_HASH=$TG_API_HASH
EOF
    echo ""
    echo "✅ Файл .env создан с вашими ключами"
else
    echo "✅ Файл .env найден"
fi

echo ""
echo "================================"
echo "✅ Установка завершена!"
echo ""
echo "🚀 Запускаю приложение..."
echo ""

# Загружаем переменные из .env и запускаем
export $(grep -v '^#' .env | xargs)
uv run python tg_audit.py
