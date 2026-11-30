@echo off
:: ==========================================================================
:: PX: Proxy Wrapper for Commands
::
:: Изменения:
::  * Команда запускается через call с отложенным раскрытием (!VAR!), поэтому
::    кавычки внутри команды больше не ломают разбор if и путей с пробелами.
::  * start "C:\path with spaces\app.exe" — подставляется пустой заголовок,
::    запускается приложение, а не пустая консоль.
::  * Пароль может содержать двоеточия (токен * в for /f).
:: ==========================================================================
setlocal

:: Проверяем, затребована ли справка или аргументы отсутствуют
if "%~1"=="" goto :help
if "%~1"=="?" goto :help
if "%~1"=="/?" goto :help
if "%~1"=="--help" goto :help
if "%~1"=="-h" goto :help

:: Парсим строку вида ip:port:login:password
:: (последний токен * сохраняет двоеточия внутри пароля)
for /f "tokens=1,2,3,* delims=:" %%a in ("%~1") do (
    set "P_IP=%%a"
    set "P_PORT=%%b"
    set "P_USER=%%c"
    set "P_PASS=%%d"
)

:: Собираем URL для прокси
set "PROXY_URL=http://%P_USER%:%P_PASS%@%P_IP%:%P_PORT%"

:: Устанавливаем переменные окружения
set "HTTP_PROXY=%PROXY_URL%"
set "HTTPS_PROXY=%PROXY_URL%"

:: Отложенное раскрытие нужно ниже: без него кавычки в команде рвут разбор if
setlocal EnableDelayedExpansion

:: Выделяем команду для запуска (всё, что идёт после строки прокси)
set "CMD_LINE="
for /f "tokens=1,* delims= " %%a in ("%*") do set "CMD_LINE=%%b"

:: Если команды нет, выводим текущий конфиг
if not defined CMD_LINE (
    echo Proxy Env Vars prepared:
    echo !PROXY_URL!
    echo.
    echo Tip: Use 'px ?' for examples.
    exit /b 1
)

:: start трактует первый аргумент в кавычках как заголовок окна.
:: Поэтому для "start <путь>" подставляем пустой заголовок: start "" <путь>.
:: Если заголовок уже задан (start "" ...), ничего не меняем.
for /f "tokens=1,* delims= " %%a in ("!CMD_LINE!") do (
    set "T1=%%a"
    set "T2=%%b"
)
if /i "!T1!"=="start" (
    if not "!T2:~0,2!"=="""" (
        set "CMD_LINE=start "" !T2!"
    )
)

:: Запускаем переданную команду
echo [Proxy Active] Running: !CMD_LINE!
call !CMD_LINE!
exit /b !ERRORLEVEL!

:help
echo ======================================================
echo PX: Proxy Wrapper for Commands
echo ======================================================
echo Usage:
echo   px IP:PORT:LOGIN:PASS [command]
echo.
echo Examples:
echo   1. Check IP via curl:
echo      px 1.2.3.4:8080:user:pass curl ifconfig.me
echo.
echo   2. Install python packages:
echo      px 1.2.3.4:8080:user:pass pip install requests
echo.
echo   3. Run poetry commands:
echo      px 1.2.3.4:8080:user:pass poetry update
echo.
echo   4. Set vars for current session only (no command):
echo      px 1.2.3.4:8080:user:pass
echo.
echo   5. Start a GUI app from a path with spaces (title handled automatically):
echo      px 1.2.3.4:8080:user:pass start "D:\Programs\ML AI Code\ML AI Code.exe"
echo.
echo Note: If your password contains special chars (like ^&),
echo wrap the whole proxy string in double quotes:
echo   px "1.2.3.4:80:user:p@ss&word" command
echo ======================================================
exit /b
