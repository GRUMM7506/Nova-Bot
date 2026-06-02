@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ===================================================
echo      Установка и запуск Akbar's Nova Bot
echo ===================================================
echo.

:: 1. Проверка и создание виртуального окружения
if not exist "venv\Scripts\activate.bat" (
    echo [1/4] Создание виртуального окружения...
    python -m venv venv
    if errorlevel 1 (
        echo Ошибка при создании виртуального окружения. Убедитесь, что Python установлен.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Виртуальное окружение найдено.
)

:: 2. Активация и установка зависимостей
echo [2/4] Активация окружения и установка зависимостей...
call venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt
if errorlevel 1 (
    echo Ошибка при установке зависимостей.
    pause
    exit /b 1
)

:: 3. Настройка .env файла
if not exist ".env" (
    echo [3/4] Файл .env не найден. Настройка конфигурации...
    echo.
    set /p TELEGRAM_TOKEN="Введите токен Telegram бота (от @BotFather): "
    
    echo.
    echo Выберите AI провайдера:
    echo 1 - LM Studio (локальная нейросеть, бесплатно)
    echo 2 - OpenAI (требуется API ключ)
    echo 3 - Gemini (требуется API ключ)
    set /p PROVIDER_CHOICE="Ваш выбор (1/2/3) [по умолчанию 1]: "

    if "!PROVIDER_CHOICE!"=="" set PROVIDER_CHOICE=1
    
    if "!PROVIDER_CHOICE!"=="1" (
        set AI_PROVIDER=lm_studio
    ) else if "!PROVIDER_CHOICE!"=="2" (
        set AI_PROVIDER=openai
        set /p OPENAI_API_KEY="Введите OpenAI API ключ: "
    ) else if "!PROVIDER_CHOICE!"=="3" (
        set AI_PROVIDER=gemini
        set /p GEMINI_API_KEY="Введите Gemini API ключ: "
    ) else (
        set AI_PROVIDER=lm_studio
    )

    :: Создание .env файла
    (
    echo # --- TELEGRAM SETTINGS ---
    echo TELEGRAM_TOKEN=!TELEGRAM_TOKEN!
    echo.
    echo # --- AI PROVIDER SELECTION ---
    echo AI_PROVIDER=!AI_PROVIDER!
    echo.
    
    if "!AI_PROVIDER!"=="openai" (
        echo # --- OPENAI CONFIGURATION ---
        echo OPENAI_API_KEY=!OPENAI_API_KEY!
        echo OPENAI_MODEL=gpt-4o-mini
    ) else if "!AI_PROVIDER!"=="gemini" (
        echo # --- GEMINI CONFIGURATION ---
        echo GEMINI_API_KEY=!GEMINI_API_KEY!
        echo GEMINI_MODEL=gemini-1.5-flash
    ) else (
        echo # --- LM STUDIO CONFIGURATION ---
        echo LM_STUDIO_URL=http://localhost:1234/v1/chat/completions
        echo LM_MODEL=google/gemma-4-e4b
    )
    
    echo.
    echo # --- BOT INTERACTION SETTINGS ---
    echo TEMPERATURE=0.7
    echo MAX_HISTORY=20
    echo MAX_TOKENS=4096
    echo TG_LIMIT=4000
    echo MSG_DELAY=0.6
    echo.
    echo # --- LOGGING ^& SEARCH CONSTRAINTS ---
    echo LOG_CONTEXT_LINES=14
    echo LOG_SEARCH_LIMIT=1200
    echo WEB_SEARCH_RESULTS=4
    echo WEB_PAGE_CHARS=12000
    echo SHORT_MSG_THRESHOLD=60
    ) > .env

    echo.
    echo .env файл успешно создан!
) else (
    echo [3/4] Файл .env уже существует.
)

:: 4. Запуск бота
echo [4/4] Запуск бота...
echo.
python bot.py

pause
