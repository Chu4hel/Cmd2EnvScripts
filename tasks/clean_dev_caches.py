import argparse
import glob
import os
import shutil
import subprocess
import time

from _utils import print_color, Colors, cleanup_folder, try_remove_file, try_remove_dir

# Аргументы
parser = argparse.ArgumentParser(description='Clean developer caches.')
parser.add_argument('--days', type=int, default=30, help='Delete files older than N days')
args = parser.parse_args()

USERS_DIR = r"C:\Users"

print_color(f"--- Запуск очистки кэша (старше {args.days} дней) ---", Colors.HEADER)

# Список путей (относительно пользователя)
CACHE_PATHS = [
    # poetry & python
    r"AppData\Local\pypoetry\Cache\artifacts",
    r"AppData\Local\pypoetry\Cache\cache",
    r"AppData\Local\pip\cache",
    r"AppData\Local\uv\cache",

    # npm / node
    r"AppData\Local\node-gyp\Cache",
    r"AppData\Local\npm-cache",
    r"AppData\Roaming\npm-cache",

    # Electron Apps (Discord, FACEIT, pgAdmin, SteelSeries, YandexMusic, Postman, etc)
    r"AppData\Roaming\discord\Cache",
    r"AppData\Roaming\discord\Code Cache",
    r"AppData\Roaming\discord\GPUCache",
    r"AppData\Roaming\discord\DawnWebGPUCache",
    r"AppData\Roaming\discord\DawnGraphiteCache",
    r"AppData\Roaming\discord\logs",

    r"AppData\Roaming\FACEIT\Code Cache",
    r"AppData\Roaming\FACEIT\Cache",
    r"AppData\Roaming\FACEIT\GPUCache",
    r"AppData\Roaming\FACEIT\DawnWebGPUCache",
    r"AppData\Roaming\FACEIT\DawnGraphiteCache",

    r"AppData\Roaming\pgadmin4\Code Cache",
    r"AppData\Roaming\pgadmin4\Cache",
    r"AppData\Roaming\pgadmin4\GPUCache",
    r"AppData\Roaming\pgadmin4\DawnWebGPUCache",
    r"AppData\Roaming\pgadmin4\DawnGraphiteCache",

    r"AppData\Roaming\steelseries-gg-client\Cache",
    r"AppData\Roaming\steelseries-gg-client\Code Cache",
    r"AppData\Roaming\steelseries-gg-client\GPUCache",
    r"AppData\Roaming\steelseries-gg-client\DawnWebGPUCache",
    r"AppData\Roaming\steelseries-gg-client\DawnGraphiteCache",

    r"AppData\Roaming\YandexMusic\Cache",
    r"AppData\Roaming\YandexMusic\GPUCache",
    r"AppData\Roaming\YandexMusic\Code Cache",
    r"AppData\Roaming\YandexMusic\logs",
    r"AppData\Roaming\YandexMusic\DawnWebGPUCache",
    r"AppData\Roaming\YandexMusic\DawnGraphiteCache",

    r"AppData\Roaming\Postman\Cache",
    r"AppData\Roaming\Postman\Code Cache",
    r"AppData\Roaming\Postman\logs",

    r"AppData\Roaming\com.adobe.dunamis",

    r"AppData\Roaming\Blackmagic Design\DaVinci Resolve\Support\logs",
    r"AppData\Roaming\Blackmagic Design\DaVinci Resolve\Support\.crashreport",

    # Steam
    r"AppData\Local\Steam\htmlcache\Cache",
    r"AppData\Local\Steam\htmlcache\Code Cache",
    r"AppData\Local\Steam\htmlcache\GPUCache",
    r"AppData\Local\Steam\htmlcache\DawnWebGPUCache",

    r"AppData\Local\ms-playwright",

    # Microsoft Edge (системный кэш)
    r"AppData\Local\Microsoft\Edge\User Data\Default\Cache",
    r"AppData\Local\Microsoft\Edge\User Data\Default\Code Cache",
    r"AppData\Local\Microsoft\Edge\User Data\Default\Service Worker",
    r"AppData\Local\Microsoft\Edge\User Data\Default\GPUCache",
    r"AppData\Local\Microsoft\Edge\User Data\Default\DawnWebGPUCache",
    r"AppData\Local\Microsoft\Edge\User Data\Default\DawnGraphiteCache",
    r"AppData\Local\Microsoft\Edge\User Data\Default\DawnCache",

    # Pixso (UI/UX Design tool)
    r"AppData\Roaming\Pixso\Cache",
    r"AppData\Roaming\Pixso\Code Cache",
    r"AppData\Roaming\Pixso\Service Worker",
    r"AppData\Roaming\Pixso\GPUCache",
    r"AppData\Roaming\Pixso\DawnWebGPUCache",
    r"AppData\Roaming\Pixso\DawnGraphiteCache",
    r"AppData\Roaming\Pixso\DawnCache",

    r".lmstudio\server-logs",

    r".nuget\packages",
]

SQUIRREL_APPS = [
    r"AppData\Local\FACEIT",
    r"AppData\Local\GitHubDesktop"
]

# Пути, не привязанные к пользователям
SYSTEM_PATHS = [
    os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'LiveKernelReports'),
    os.path.join(os.environ.get('SystemDrive', 'C:') + os.sep, '$Recycle.Bin'),
    os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'Temp'),
]

# Получаем пользователей
try:
    users = os.listdir(USERS_DIR)
except OSError:
    users = []

for user in users:
    user_path = os.path.join(USERS_DIR, user)
    if not os.path.isdir(user_path):
        continue

    # 1. Стандартная очистка путей
    for rel_path in CACHE_PATHS:
        full_path = os.path.join(user_path, rel_path)
        if os.path.exists(full_path):
            print_color(f"Обработка для {user}: {rel_path}", Colors.GRAY)
            count = cleanup_folder(full_path, days_old=args.days)
            if count > 0:
                print_color(f"  -> Очищено файлов: {count}", Colors.OKGREEN)

    # 2. Postman Partitions (UUID папки)
    postman_parts = os.path.join(user_path, r"AppData\Roaming\Postman\Partitions")
    if os.path.exists(postman_parts):
        print_color(f"Очистка Postman Partitions для {user}...", Colors.GRAY)
        try:
            for uuid_folder in os.listdir(postman_parts):
                cache_path = os.path.join(postman_parts, uuid_folder, "Cache")
                cleanup_folder(cache_path, days_old=args.days)
        except OSError:
            pass

    # 3. Яндекс.Диск (удаление старых версий)
    yandex_path = os.path.join(user_path, r"AppData\Roaming\Yandex\YandexDisk2")
    if os.path.exists(yandex_path):
        print_color(f"Анализ Яндекс.Диска для {user}...", Colors.GRAY)
        try:
            versions = [x for x in os.listdir(yandex_path)
                        if os.path.isdir(os.path.join(yandex_path, x)) and x[0].isdigit()]
            versions.sort()

            if len(versions) > 1:
                old_versions = versions[:-1]
                current_version = versions[-1]

                for old in old_versions:
                    print_color(f"  Удаление старой версии: {old}", Colors.WARNING)
                    try_remove_dir(os.path.join(yandex_path, old))

                # Чистим инсталлятор
                current_path = os.path.join(yandex_path, current_version)
                for file in glob.glob(os.path.join(current_path, "*Installer*.exe")):
                    print_color("  Удаление лишнего инсталлятора...", Colors.WARNING)
                    try_remove_file(file)
        except OSError:
            pass

    # --- Очистка старых версий Squirrel-приложений (FACEIT, GitHub Desktop и др.) ---
    for rel_app_path in SQUIRREL_APPS:
        full_app_path = os.path.join(user_path, rel_app_path)
        if os.path.exists(full_app_path):
            app_name = os.path.basename(rel_app_path)
            try:
                # 1. Находим все папки версий вида app-X.X.X
                app_dirs = [
                    x for x in os.listdir(full_app_path)
                    if os.path.isdir(os.path.join(full_app_path, x)) and x.startswith("app-")
                ]

                # Сортируем версии (чтобы свежая оказалась в конце)
                app_dirs.sort(key=lambda x: [int(p) for p in x.replace("app-", "").split(".") if p.isdigit()])

                # Если версий больше одной — стираем все старые, оставляя последнюю
                if len(app_dirs) > 1:
                    old_apps = app_dirs[:-1]
                    for old in old_apps:
                        print_color(f"  Удаление старой версии {app_name}: {old}", Colors.WARNING)
                        try_remove_dir(os.path.join(full_app_path, old))
            except OSError:
                pass

    # --- Очистка старых движков LM Studio (llama.cpp) ---
    lm_backends = os.path.join(user_path, r".lmstudio\extensions\backends")
    if os.path.exists(lm_backends):
        try:
            # Находим все версии движков llama.cpp
            llama_dirs = [
                x for x in os.listdir(lm_backends)
                if os.path.isdir(os.path.join(lm_backends, x)) and x.startswith("llama.cpp-")
            ]
            llama_dirs.sort()  # Сортируем по имени/версии

            # Если версий больше двух — оставляем 2 самые свежие, остальные удаляем
            if len(llama_dirs) > 2:
                old_backends = llama_dirs[:-2]
                for old in old_backends:
                    print_color(f"  Удаление старого бекэнда LM Studio: {old}", Colors.WARNING)
                    try_remove_dir(os.path.join(lm_backends, old))
        except OSError:
            pass

# --- Очистка общего uv-кэша ---
# Возрастной фильтр здесь не подходит: удаление распакованных пакетов из archive-v0
# заставит активные проекты скачивать их заново. Поэтому используется `uv cache prune`:
# он убирает только недостижимые (dangling) записи и устаревшие окружения, а всё,
# на что ссылаются существующие окружения, остаётся в кэше.
print_color("--- Запуск очистки общего uv-кэша ---", Colors.HEADER)

UV_CACHE_DIRS = [
    os.environ.get('UV_CACHE_DIR'),
    r"C:\Shared_UV\cache",
]


def find_uv():
    """Ищет uv: сначала в PATH, затем в типовых местах установки."""
    found = shutil.which('uv')
    if found:
        return found

    candidates = [
        os.path.join(os.environ.get('SystemDrive', 'C:') + os.sep, 'tools', 'uv', 'uv.exe'),
        os.path.join(os.path.expanduser('~'), '.local', 'bin', 'uv.exe'),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def prune_uv_cache(cache_dir, uv_exe):
    """Чистит uv-кэш без потери нужных пакетов: prune + брошенные .tmp-папки старше N дней."""
    if not os.path.isdir(cache_dir):
        return

    print_color(f"Обработка uv-кэша: {cache_dir}", Colors.GRAY)

    if uv_exe:
        try:
            result = subprocess.run(
                [uv_exe, "cache", "prune", "--cache-dir", cache_dir],
                capture_output=True, text=True, timeout=3600
            )
            output = (result.stdout + result.stderr).strip()
            if result.returncode == 0:
                print_color("  -> uv cache prune выполнен", Colors.OKGREEN)
                if output:
                    print_color(f"     {output.splitlines()[-1]}", Colors.GRAY)
            else:
                print_color(f"  uv cache prune завершился с кодом {result.returncode}", Colors.WARNING)
        except (OSError, subprocess.SubprocessError) as error:
            print_color(f"  Не удалось выполнить uv cache prune: {error}", Colors.WARNING)
    else:
        print_color("  uv не найден, prune пропущен", Colors.WARNING)

    # .tmpXXXXXX остаются после прерванных запусков uv; свежие (возможно, активные) не трогаем
    limit_time = time.time() - (args.days * 86400) if args.days > 0 else None
    removed = 0
    try:
        tmp_entries = [x for x in os.listdir(cache_dir) if x.startswith('.tmp')]
    except OSError:
        tmp_entries = []

    for name in tmp_entries:
        tmp_path = os.path.join(cache_dir, name)
        try:
            if limit_time is None or os.path.getmtime(tmp_path) < limit_time:
                try_remove_dir(tmp_path)
                removed += 1
        except OSError:
            pass

    if removed > 0:
        print_color(f"  -> Удалено брошенных .tmp-папок: {removed}", Colors.OKGREEN)


uv_exe_path = find_uv()
for uv_cache_dir in dict.fromkeys(x for x in UV_CACHE_DIRS if x):
    prune_uv_cache(uv_cache_dir, uv_exe_path)

# --- Системная очистка ---
print_color("--- Запуск системной очистки ---", Colors.HEADER)

import ctypes

if not ctypes.windll.shell32.IsUserAnAdmin():
    print_color("Предупреждение: Системная очистка может быть неполной без прав администратора.", Colors.WARNING)

for sys_path in SYSTEM_PATHS:
    if os.path.exists(sys_path):
        print_color(f"Обработка системного пути: {sys_path}", Colors.GRAY)
        # cleanup_folder применит ваш фильтр --days к файлам внутри
        count = cleanup_folder(sys_path, days_old=args.days)
        if count > 0:
            print_color(f"  -> Удалено файлов: {count}", Colors.OKGREEN)

# Если нужно принудительно очистить корзину полностью (без учета дней),
# можно добавить вызов команды rd /s /q (но лучше придерживаться вашего фильтра по дням)

print_color("--- Готово ---", Colors.HEADER)
