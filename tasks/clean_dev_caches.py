import argparse
import glob
import os
import shutil
import stat
import subprocess
import sys
import time

from _utils import print_color, Colors, cleanup_folder, try_remove_file, try_remove_dir

# Аргументы
parser = argparse.ArgumentParser(description='Clean developer caches.')
parser.add_argument('--days', type=int, default=30, help='Delete files older than N days')
parser.add_argument('--uv-stale-days', type=int, default=90,
                    help='Удалять пакеты и окружения из uv-кэша, не изменявшиеся дольше N дней (по умолчанию 90)')
parser.add_argument('--uv-dry-run', action='store_true',
                    help='Только показать, что будет удалено из uv-кэша, без удаления')
parser.add_argument('--skip-package-cache', action='store_true',
                    help=r'Не чистить C:\ProgramData\Package Cache (склад установщиков Windows)')
parser.add_argument('--agent-chats', action='store_true',
                    help='Режим очистки чатов ИИ-агентов (обычная очистка кэшей не запускается)')
parser.add_argument('--agent-profile', default=r'C:\Users\SergoWork',
                    help='Профиль пользователя, где лежат папки агентов')
parser.add_argument('--agent-retention-days', type=int, default=90,
                    help='Чаты без активности старше N дней идут в карантин (по умолчанию 90)')
parser.add_argument('--agent-dead-years', type=float, default=1.5,
                    help='Целая папка агента, если всё внутри старше N лет (по умолчанию 1.5)')
parser.add_argument('--agent-archive', default=r'C:\Users\SergoWork\_agent_chat_archive',
                    help='Куда перемещать кандидатов вместо немедленного удаления')
parser.add_argument('--agent-apply', action='store_true',
                    help='Реально перемещать в карантин (по умолчанию только dry-run)')
parser.add_argument('--agent-purge-archive', action='store_true',
                    help='Удалять из архива файлы старше --agent-retention-days')
args = parser.parse_args()

# ---------------------------------------------------------------------------
# Автоочистка чатов ИИ-агентов. Выделенный режим: --agent-chats.
# Ничего не делает без --agent-apply: по умолчанию только печатает кандидатов.
# ---------------------------------------------------------------------------

AGENT_PROFILE = args.agent_profile
AGENT_ARCHIVE = args.agent_archive

# Только эти папки считаются папками ИИ-агентов. Junction/симлинки не трогаем.
AGENT_FOLDERS = [
    ".agent_inbox", ".agent_outbox", ".browser-stealth-mcp", ".codebuddy",
    ".codeium", ".gemini", ".gigacode", ".gigacode-desktop", ".issues",
    ".knowledge-center-context", ".ML AI Code", ".mlai", ".qmind", ".qoder",
    ".qwen", ".sheetagent", ".trae", ".trae-aicc", ".windsurf", ".workbuddy",
    ".workbuddy-ai", ".workbuddy-key-fallback", "ai_completion", "data",
    "ML AI Code", "profile", "prompts",
]


def agent_listdir(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


def agent_is_reparse(path):
    try:
        attrs = getattr(os.lstat(path), "st_file_attributes", 0)
        return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except (AttributeError, OSError):
        return False


def agent_last_activity(path):
    """Самая свежая mtime внутри файла/папки. Это и есть 'последнее использование'."""
    try:
        if os.path.isfile(path):
            return os.path.getmtime(path)
        if not os.path.isdir(path) or agent_is_reparse(path):
            return None
        newest = os.path.getmtime(path)
        for root, dirs, files in os.walk(path, topdown=True, onerror=lambda e: None):
            dirs[:] = [d for d in dirs if not agent_is_reparse(os.path.join(root, d))]
            for name in files:
                fp = os.path.join(root, name)
                try:
                    if agent_is_reparse(fp):
                        continue
                    m = os.path.getmtime(fp)
                    if m > newest:
                        newest = m
                except OSError:
                    pass
        return newest
    except OSError:
        return None


def agent_size(path):
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for root, dirs, files in os.walk(path, topdown=True, onerror=lambda e: None):
        dirs[:] = [d for d in dirs if not agent_is_reparse(os.path.join(root, d))]
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def agent_rel(path):
    try:
        return os.path.relpath(path, AGENT_PROFILE)
    except ValueError:
        return os.path.basename(path.rstrip(os.sep))


def agent_archive_path(src):
    base = os.path.join(AGENT_ARCHIVE, time.strftime("%Y-%m"), agent_rel(src))
    dest, i = base, 1
    while os.path.exists(dest):
        dest = f"{base}.{i}"
        i += 1
    return dest


def agent_move(src):
    dest = agent_archive_path(src)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(src, dest)
        return dest
    except (OSError, shutil.Error) as error:
        print_color(f"  Не удалось переместить {src}: {error}", Colors.WARNING)
        return None


def agent_collect_chats(cutoff):
    """Список (группа, путь) для чатов, у которых последняя активность старше cutoff."""
    out = []
    gemini = os.path.join(AGENT_PROFILE, ".gemini", "antigravity-cli")

    for name in agent_listdir(os.path.join(gemini, "conversations")):
        p = os.path.join(gemini, "conversations", name)
        if os.path.isfile(p) and name.lower().endswith(".db"):
            m = agent_last_activity(p)
            if m is not None and m < cutoff:
                out.append(("Gemini/conversations", p))

    brain = os.path.join(gemini, "brain")
    for name in agent_listdir(brain):
        p = os.path.join(brain, name)
        if os.path.isdir(p) and not agent_is_reparse(p):
            m = agent_last_activity(p)
            if m is not None and m < cutoff:
                out.append(("Gemini/brain", p))

    sessions = os.path.join(AGENT_PROFILE, ".mlai", "sessions")
    for name in agent_listdir(sessions):
        p = os.path.join(sessions, name)
        if os.path.isdir(p) and not agent_is_reparse(p):
            m = agent_last_activity(p)
            if m is not None and m < cutoff:
                out.append(("MLAI/sessions", p))

    chats = os.path.join(AGENT_PROFILE, "ML AI Code", "Chats")
    for name in agent_listdir(chats):
        p = os.path.join(chats, name)
        if os.path.isdir(p) and name.startswith("chat-") and not agent_is_reparse(p):
            m = agent_last_activity(p)
            if m is not None and m < cutoff:
                out.append(("ML AI Code/Chats", p))

    for rel, group in ((r".qoder\projects", "Qoder/projects"),
                       (r".workbuddy-ai\projects", "WorkBuddy/projects")):
        root = os.path.join(AGENT_PROFILE, rel)
        if not os.path.isdir(root):
            continue
        for r, dirs, files in os.walk(root, topdown=True, onerror=lambda e: None):
            dirs[:] = [d for d in dirs if not agent_is_reparse(os.path.join(r, d))]
            for name in files:
                if not name.lower().endswith(".jsonl"):
                    continue
                p = os.path.join(r, name)
                m = agent_last_activity(p)
                if m is not None and m < cutoff:
                    out.append((group, p))
    return out


def agent_collect_dead_folders(dead_cutoff):
    out = []
    for name in AGENT_FOLDERS:
        p = os.path.join(AGENT_PROFILE, name)
        if not os.path.isdir(p) or agent_is_reparse(p):
            continue
        m = agent_last_activity(p)
        if m is not None and m < dead_cutoff:
            out.append(p)
    return out


def clean_agent_chats():
    print_color(f"--- Автоочистка чатов ИИ-агентов (профиль: {AGENT_PROFILE}) ---", Colors.HEADER)
    cutoff = time.time() - args.agent_retention_days * 86400
    dead_cutoff = time.time() - args.agent_dead_years * 365.25 * 86400

    chats = agent_collect_chats(cutoff)
    by_group = {}
    for group, path in chats:
        by_group.setdefault(group, []).append(path)
    for group in sorted(by_group):
        items = by_group[group]
        mb = sum(agent_size(p) for p in items) / 2 ** 20
        print_color(f"  {group}: {len(items)} объектов, {mb:.1f} МБ", Colors.GRAY)

    if by_group.get("WorkBuddy/projects"):
        print_color("  Внимание: после карантина WorkBuddy проверьте storage\\...\\conversation-list.json",
                    Colors.WARNING)

    dead = agent_collect_dead_folders(dead_cutoff)
    dead_mb = sum(agent_size(p) for p in dead) / 2 ** 20
    print_color(f"  Папки агентов без активности >{args.agent_dead_years} лет: {len(dead)}, {dead_mb:.1f} МБ",
                Colors.GRAY)

    total = len(chats) + len(dead)
    if total == 0:
        print_color("  Кандидатов нет", Colors.OKGREEN)
        return

    if not args.agent_apply:
        print_color(f"  DRY-RUN: {total} объектов в карантин НЕ перемещено. Добавьте --agent-apply",
                    Colors.WARNING)
        for _, p in chats[:15]:
            print_color(f"     {p}", Colors.GRAY)
        if len(chats) > 15:
            print_color(f"     ... и ещё {len(chats) - 15} чатов", Colors.GRAY)
        for p in dead:
            print_color(f"     [вся папка] {p}", Colors.WARNING)
        return

    moved = 0
    for _, p in chats:
        if agent_move(p):
            moved += 1
    for p in dead:
        dest = agent_move(p)
        if dest:
            print_color(f"  Вся папка в карантин: {p} -> {dest}", Colors.WARNING)
            moved += 1
    print_color(f"  Перемещено в карантин: {moved} (архив: {AGENT_ARCHIVE})", Colors.OKGREEN)

    if args.agent_purge_archive and os.path.isdir(AGENT_ARCHIVE):
        purge_cutoff = time.time() - args.agent_retention_days * 86400
        removed = 0
        for root, dirs, files in os.walk(AGENT_ARCHIVE, topdown=False):
            for name in files:
                p = os.path.join(root, name)
                try:
                    if os.path.getmtime(p) < purge_cutoff:
                        os.remove(p)
                        removed += 1
                except OSError:
                    pass
            for name in dirs:
                p = os.path.join(root, name)
                try:
                    if not os.listdir(p) and os.path.getmtime(p) < purge_cutoff:
                        os.rmdir(p)
                except OSError:
                    pass
        print_color(f"  Из архива удалено файлов: {removed}", Colors.WARNING)


if args.agent_chats:
    clean_agent_chats()
    print_color("--- Готово ---", Colors.HEADER)
    sys.exit(0)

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
# Защита: без рабочего uv в кэше не удаляется ничего, и чистка не идёт по постороннему каталогу.
print_color("--- Запуск очистки общего uv-кэша ---", Colors.HEADER)

UV_CACHE_DIRS = [
    os.environ.get('UV_CACHE_DIR'),
    r"C:\Shared_UV\cache",
]

UV_CACHE_BUCKETS = (
    'archive-v', 'wheels-v', 'sdists-v', 'built-wheels-v',
    'environments-v', 'git-v', 'simple-v', 'builds-v', 'files-v',
)


def find_uv():
    """Ищет uv и проверяет, что найденный файл действительно uv. Возвращает путь или None."""
    home = os.path.expanduser('~')
    local_app_data = os.environ.get('LOCALAPPDATA') or os.path.join(home, 'AppData', 'Local')

    candidates = [shutil.which('uv'), shutil.which('uv.exe')]
    candidates += [
        os.path.join(os.environ.get('SystemDrive', 'C:') + os.sep, 'tools', 'uv', 'uv.exe'),
        os.path.join(home, '.local', 'bin', 'uv.exe'),
        os.path.join(home, '.cargo', 'bin', 'uv.exe'),
        os.path.join(local_app_data, 'Microsoft', 'WinGet', 'Links', 'uv.exe'),
        os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'uv', 'uv.exe'),
    ]

    for candidate in dict.fromkeys(x for x in candidates if x):
        if not os.path.isfile(candidate):
            continue
        try:
            check = subprocess.run([candidate, '--version'], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if check.returncode == 0 and check.stdout.strip().startswith('uv '):
            return candidate
        print_color(f"  {candidate} не похож на uv, пропуск", Colors.WARNING)
    return None


def looks_like_uv_cache(cache_dir):
    """Страхует от чистки постороннего каталога, если UV_CACHE_DIR задан неверно."""
    try:
        entries = os.listdir(cache_dir)
    except OSError:
        return False
    if 'CACHEDIR.TAG' in entries:
        return True
    return any(name.startswith(UV_CACHE_BUCKETS) for name in entries)


def newest_mtime_and_size(path):
    """Возвращает (самый свежий mtime внутри записи, размер в байтах)."""
    try:
        newest = os.path.getmtime(path)
    except OSError:
        return None, 0

    if not os.path.isdir(path):
        try:
            return newest, os.path.getsize(path)
        except OSError:
            return newest, 0

    size = 0
    for root, _, files in os.walk(path):
        for file_name in files:
            file_path = os.path.join(root, file_name)
            try:
                size += os.path.getsize(file_path)
                newest = max(newest, os.path.getmtime(file_path))
            except OSError:
                pass
    return newest, size


def stale_uv_entries(cache_dir, stale_days):
    """Записи uv-кэша (пакеты, окружения, git/simple-кэш), не изменявшиеся дольше stale_days."""
    cutoff = time.time() - stale_days * 86400
    try:
        buckets = [x for x in os.listdir(cache_dir) if x.startswith(UV_CACHE_BUCKETS)]
    except OSError:
        return []

    stale = []
    for bucket in buckets:
        bucket_path = os.path.join(cache_dir, bucket)
        if not os.path.isdir(bucket_path):
            continue
        try:
            entries = os.listdir(bucket_path)
        except OSError:
            continue
        for name in entries:
            # .lock, .gitignore, CACHEDIR.TAG и брошенные .tmp* не трогаем
            if name.startswith('.'):
                continue
            entry_path = os.path.join(bucket_path, name)
            newest, size = newest_mtime_and_size(entry_path)
            if newest is not None and newest < cutoff:
                stale.append((entry_path, size, newest))
    return stale


def prune_stale_uv_entries(cache_dir, stale_days):
    """Удаляет записи кэша старше stale_days (сами пакеты скачаются заново при необходимости)."""
    stale = stale_uv_entries(cache_dir, stale_days)
    if not stale:
        print_color(f"  Записей старше {stale_days} дн. нет", Colors.GRAY)
        return

    total_size = sum(size for _, size, _ in stale)
    removed = 0
    for entry_path, _, _ in stale:
        try:
            if os.path.isdir(entry_path):
                try_remove_dir(entry_path)
            else:
                os.remove(entry_path)
            removed += 1
        except OSError:
            pass

    print_color(
        f"  -> Удалено записей кэша старше {stale_days} дн.: {removed} ({total_size / 2 ** 30:.2f} ГБ)",
        Colors.OKGREEN
    )


def prune_uv_cache(cache_dir, uv_exe):
    """Чистит uv-кэш только через успешный `uv cache prune`; иначе ничего не удаляет."""
    if not os.path.isdir(cache_dir):
        return False

    if not looks_like_uv_cache(cache_dir):
        print_color(f"  {cache_dir} не похож на uv-кэш, чистка пропущена", Colors.WARNING)
        return False

    print_color(f"Обработка uv-кэша: {cache_dir}", Colors.GRAY)

    if args.uv_dry_run:
        stale = stale_uv_entries(cache_dir, args.uv_stale_days)
        total = sum(size for _, size, _ in stale)
        print_color(
            f"  dry-run: старше {args.uv_stale_days} дн. — {len(stale)} записей ({total / 2 ** 30:.2f} ГБ), ничего не удалено",
            Colors.WARNING
        )
        for entry_path, size, _ in sorted(stale, key=lambda x: x[1], reverse=True)[:5]:
            print_color(f"     {entry_path} — {size / 2 ** 20:.1f} МБ", Colors.GRAY)
        return True

    if not uv_exe:
        print_color("  uv недоступен: кэш не трогаем, чтобы проекты не качали пакеты заново", Colors.WARNING)
        return False

    pruned = False
    try:
        result = subprocess.run(
            [uv_exe, "cache", "prune", "--cache-dir", cache_dir],
            capture_output=True, text=True, timeout=3600
        )
        output = (result.stdout + result.stderr).strip()
        if result.returncode == 0:
            pruned = True
            print_color("  -> uv cache prune выполнен", Colors.OKGREEN)
            if output:
                print_color(f"     {output.splitlines()[-1]}", Colors.GRAY)
        else:
            reason = output.splitlines()[-1] if output else 'без пояснений'
            print_color(f"  uv cache prune завершился с кодом {result.returncode} ({reason}), кэш не трогаем", Colors.WARNING)
    except (OSError, subprocess.SubprocessError) as error:
        print_color(f"  Не удалось выполнить uv cache prune: {error}. Кэш не трогаем", Colors.WARNING)

    if not pruned:
        return False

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

    prune_stale_uv_entries(cache_dir, args.uv_stale_days)

    return True


uv_exe_path = find_uv()
if uv_exe_path is None:
    print_color("uv не найден в PATH и типовых местах установки — общий uv-кэш оставлен без изменений.", Colors.WARNING)
    print_color("  Установите uv: winget install --id=astral-sh.uv (или pip install uv)", Colors.GRAY)
else:
    print_color(f"  Используется uv: {uv_exe_path}", Colors.GRAY)

for uv_cache_dir in dict.fromkeys(x for x in UV_CACHE_DIRS if x):
    prune_uv_cache(uv_cache_dir, uv_exe_path)

# --- Склад установщиков Windows (Package Cache) ---
# Здесь лежат оригинальные .msi/.exe установленных продуктов: они нужны при
# «Изменить/Восстановить/Удалить» (Visual Studio, .NET, VC++ Redist и т.п.).
# Удаление записей старше --days освобождает место, но ремонт/удаление таких
# продуктов позже потребует повторной загрузки установщика. Отключить: --skip-package-cache.
PACKAGE_CACHE_DIR = r"C:\ProgramData\Package Cache"


def clean_package_cache(package_cache_dir, days_old):
    """Удаляет целиком записи склада установщиков, не изменявшиеся дольше days_old дней."""
    if not os.path.isdir(package_cache_dir):
        return

    cutoff = time.time() - days_old * 86400
    print_color(f"Обработка склада установщиков: {package_cache_dir}", Colors.GRAY)

    try:
        entries = os.listdir(package_cache_dir)
    except OSError as error:
        print_color(f"  Нет доступа: {error}", Colors.WARNING)
        return

    freed = 0
    removed = 0
    failed = 0
    for name in entries:
        entry_path = os.path.join(package_cache_dir, name)
        newest, size = newest_mtime_and_size(entry_path)
        if newest is None or newest >= cutoff:
            continue
        try:
            if os.path.isdir(entry_path):
                shutil.rmtree(entry_path)
            else:
                os.remove(entry_path)
            removed += 1
            freed += size
        except OSError:
            failed += 1

    if removed or failed:
        print_color(f"  -> Удалено записей: {removed} (освобождено {freed / 2 ** 30:.2f} ГБ)", Colors.OKGREEN)
    if failed:
        print_color(f"  Не удалось удалить: {failed} (нужны права администратора)", Colors.WARNING)
    if not removed and not failed:
        print_color(f"  Записей старше {days_old} дн. нет", Colors.GRAY)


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

if args.skip_package_cache:
    print_color("Склад установщиков (Package Cache) пропущен по --skip-package-cache", Colors.GRAY)
else:
    clean_package_cache(PACKAGE_CACHE_DIR, args.days)

# Если нужно принудительно очистить корзину полностью (без учета дней),
# можно добавить вызов команды rd /s /q (но лучше придерживаться вашего фильтра по дням)

print_color("--- Готово ---", Colors.HEADER)
