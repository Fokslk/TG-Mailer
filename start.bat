@echo off
chcp 866 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение...
    python -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        py -3 -m venv .venv
    )
    if not exist ".venv\Scripts\python.exe" goto :error
    echo Устанавливаю зависимости...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :error
)

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo.
    echo Создан файл .env. Заполните BOT_TOKEN, API_ID, API_HASH и ADMIN_IDS.
    notepad ".env"
    echo После заполнения запустите start.bat снова.
    pause
    exit /b 0
)

".venv\Scripts\python.exe" run.py
if errorlevel 1 (
    echo.
    echo Бот завершился с ошибкой. Смотрите logs\bot.log.
    pause
)
exit /b 0

:error
echo.
echo Не удалось создать окружение или установить зависимости.
echo Проверьте, что Python установлен и есть доступ в интернет.
pause
exit /b 1
