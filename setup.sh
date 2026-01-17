#!/bin/bash
# Telegram DumpTool - Setup Script
# Автоматическая установка и настройка

set -e

echo "📦 Telegram DumpTool - Установка"
echo "================================"
echo ""

# Проверяем Python
if ! command -v python3 &> /dev/null; then
    echo "❌ Python3 не найден. Установите Python 3.8+"
    exit 1
fi

echo "✅ Python найден: $(python3 --version)"

# Создаём виртуальное окружение
if [ ! -d ".venv" ]; then
    echo "📁 Создаю виртуальное окружение..."
    python3 -m venv .venv
fi

# Активируем и устанавливаем зависимости
echo "📥 Устанавливаю зависимости..."
source .venv/bin/activate
pip install -q -r requirements.txt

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
python tg_audit.py
