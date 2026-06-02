#!/bin/bash

echo "==================================================="
echo "     Установка и запуск Akbar's Nova Bot"
echo "==================================================="
echo ""

# 1. Проверка и создание виртуального окружения
if [ ! -f "venv/bin/activate" ]; then
    echo "[1/4] Создание виртуального окружения..."
    python3 -m venv venv
    if [ $? -ne 0 ]; then
        echo "Ошибка при создании виртуального окружения. Убедитесь, что python3-venv установлен."
        exit 1
    fi
else
    echo "[1/4] Виртуальное окружение найдено."
fi

# 2. Активация и установка зависимостей
echo "[2/4] Активация окружения и установка зависимостей..."
source venv/bin/activate
pip install --upgrade pip > /dev/null
pip install -r requirements.txt
if [ $? -ne 0 ]; then
    echo "Ошибка при установке зависимостей."
    exit 1
fi

# 3. Настройка .env файла
if [ ! -f ".env" ]; then
    echo "[3/4] Файл .env не найден. Настройка конфигурации..."
    echo ""
    read -p "Введите токен Telegram бота (от @BotFather): " TELEGRAM_TOKEN
    
    echo ""
    echo "Выберите AI провайдера:"
    echo "1 - LM Studio (локальная нейросеть, бесплатно)"
    echo "2 - OpenAI (требуется API ключ)"
    echo "3 - Gemini (требуется API ключ)"
    read -p "Ваш выбор (1/2/3) [по умолчанию 1]: " PROVIDER_CHOICE

    if [ -z "$PROVIDER_CHOICE" ]; then
        PROVIDER_CHOICE=1
    fi
    
    if [ "$PROVIDER_CHOICE" = "1" ]; then
        AI_PROVIDER="lm_studio"
    elif [ "$PROVIDER_CHOICE" = "2" ]; then
        AI_PROVIDER="openai"
        read -p "Введите OpenAI API ключ: " OPENAI_API_KEY
    elif [ "$PROVIDER_CHOICE" = "3" ]; then
        AI_PROVIDER="gemini"
        read -p "Введите Gemini API ключ: " GEMINI_API_KEY
    else
        AI_PROVIDER="lm_studio"
    fi

    # Создание .env файла
    cat <<EOF > .env
# --- TELEGRAM SETTINGS ---
TELEGRAM_TOKEN=$TELEGRAM_TOKEN

# --- AI PROVIDER SELECTION ---
AI_PROVIDER=$AI_PROVIDER

EOF
    
    if [ "$AI_PROVIDER" = "openai" ]; then
        cat <<EOF >> .env
# --- OPENAI CONFIGURATION ---
OPENAI_API_KEY=$OPENAI_API_KEY
OPENAI_MODEL=gpt-4o-mini
EOF
    elif [ "$AI_PROVIDER" = "gemini" ]; then
        cat <<EOF >> .env
# --- GEMINI CONFIGURATION ---
GEMINI_API_KEY=$GEMINI_API_KEY
GEMINI_MODEL=gemini-1.5-flash
EOF
    else
        cat <<EOF >> .env
# --- LM STUDIO CONFIGURATION ---
LM_STUDIO_URL=http://localhost:1234/v1/chat/completions
LM_MODEL=google/gemma-4-e4b
EOF
    fi

    cat <<EOF >> .env

# --- BOT INTERACTION SETTINGS ---
TEMPERATURE=0.7
MAX_HISTORY=20
MAX_TOKENS=4096
TG_LIMIT=4000
MSG_DELAY=0.6

# --- LOGGING & SEARCH CONSTRAINTS ---
LOG_CONTEXT_LINES=14
LOG_SEARCH_LIMIT=1200
WEB_SEARCH_RESULTS=4
WEB_PAGE_CHARS=12000
SHORT_MSG_THRESHOLD=60
EOF

    echo ""
    echo ".env файл успешно создан!"
else
    echo "[3/4] Файл .env уже существует."
fi

# 4. Запуск бота
echo "[4/4] Запуск бота..."
echo ""
python bot.py
