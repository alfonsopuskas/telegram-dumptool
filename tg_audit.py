"""
Telegram DumpTool v3.1
Оптимизированный инструмент для анализа Telegram-каналов.

Возможности:
- Поиск каналов по имени/username
- Выгрузка медиа (фото/видео/документы)
- Фильтр по дате
- Прогресс-бар
- Автосохранение/возобновление
- Smart rate limiting
"""
import json
import asyncio
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from telethon import TelegramClient
from telethon.tl.types import Channel
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.errors import FloodWaitError
import qrcode
from tqdm import tqdm

# --- КОНФИГ ---
# Установите переменные окружения TG_API_ID и TG_API_HASH
# или создайте файл .env с этими значениями
API_ID = os.getenv('TG_API_ID')
API_HASH = os.getenv('TG_API_HASH')

if not API_ID or not API_HASH:
    print("❌ Ошибка: не заданы TG_API_ID и TG_API_HASH")
    print("   Получите их на https://my.telegram.org")
    print("   Затем выполните:")
    print("   export TG_API_ID='ваш_id'")
    print("   export TG_API_HASH='ваш_hash'")
    exit(1)

API_ID = int(API_ID)
SESSION_NAME = 'audit_session'
MEDIA_DIR = 'media'
PROGRESS_FILE = '.dump_progress.json'
# ----------------


class ChannelCache:
    """Кэш для списка каналов"""
    def __init__(self):
        self._channels = None
        self._last_update = None
        self._ttl = 300  # 5 минут
    
    async def get(self, client):
        now = datetime.now()
        if self._channels is None or (now - self._last_update).seconds > self._ttl:
            self._channels = await self._fetch(client)
            self._last_update = now
        return self._channels
    
    async def _fetch(self, client):
        channels = []
        dialogs = await client.get_dialogs()
        for dialog in dialogs:
            entity = dialog.entity
            if isinstance(entity, Channel) and not entity.megagroup:
                channels.append({
                    'entity': entity,
                    'dialog': dialog,
                    'title': entity.title,
                    'username': entity.username or "Private"
                })
        return channels
    
    def invalidate(self):
        self._channels = None


# Глобальный кэш
channel_cache = ChannelCache()


class DateTimeEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, datetime):
            return o.strftime('%Y-%m-%d %H:%M:%S')
        return super().default(o)


# ============ UI Functions ============

def show_menu():
    print("\n" + "=" * 50)
    print("📦 TELEGRAM DUMPTOOL v3.1")
    print("=" * 50)
    print("\n📋 Выберите действие:\n")
    print("  1. Дамп ВСЕХ каналов")
    print("  2. Выбрать конкретные каналы")
    print("  3. 🔍 Поиск каналов")
    print("  4. 🔄 Продолжить прерванную выгрузку")
    print("  0. Выход")
    print()
    return input("👉 Ваш выбор: ").strip()


def prompt_choice(title, options, default=None):
    """Универсальный промпт для выбора опций"""
    print(f"\n{title}")
    for key, label in options.items():
        print(f"   {key}. {label}")
    print("   0. Назад")
    
    default_hint = f" [{default}]" if default else ""
    while True:
        choice = input(f"\n👉 Выбор{default_hint}: ").strip()
        if choice == "":
            return default
        if choice == "0":
            return "back"
        if choice in options:
            return choice
        print("❌ Неверный выбор")


def get_post_limit():
    """Запросить режим выгрузки: количество постов ИЛИ по дате"""
    print("\n📊 Режим выгрузки:")
    print("   Введите число — количество последних постов")
    print("   Или выберите период:")
    print("     w  — за неделю")
    print("     m  — за месяц")
    print("     3m — за 3 месяца")
    print("     y  — за год")
    print("     all — ВСЕ сообщения")
    print("   0 — назад")
    
    while True:
        choice = input("\n👉 Режим [15]: ").strip().lower()
        
        if choice == "":
            return 15, None
        if choice == "0":
            return "back", None
        if choice == "all":
            return None, None
        if choice == "w":
            return None, datetime.now() - timedelta(days=7)
        if choice == "m":
            return None, datetime.now() - timedelta(days=30)
        if choice == "3m":
            return None, datetime.now() - timedelta(days=90)
        if choice == "y":
            return None, datetime.now() - timedelta(days=365)
        
        try:
            limit = int(choice)
            if limit < 0:
                print("❌ Введите положительное число")
                continue
            return limit, None
        except ValueError:
            print("❌ Неверный ввод. Используйте: число, w, m, 3m, y, all или 0")



def get_media_option():
    options = {
        "1": "Только текст (быстро)",
        "2": "Текст + фото",
        "3": "Текст + фото + видео",
        "4": "Всё (фото, видео, документы)"
    }
    choice = prompt_choice("� Выгружать медиа-файлы?", options, "1")
    
    if choice == "back":
        return "back"
    
    media_configs = {
        "1": {"photo": False, "video": False, "document": False},
        "2": {"photo": True, "video": False, "document": False},
        "3": {"photo": True, "video": True, "document": False},
        "4": {"photo": True, "video": True, "document": True}
    }
    return media_configs.get(choice, media_configs["1"])


# ============ Channel Selection ============

def search_channels(channels, query):
    query = query.lower().strip().lstrip('@')
    return [
        ch for ch in channels
        if query in ch['title'].lower() or 
           (ch['username'] != "Private" and query in ch['username'].lower())
    ]


async def select_channels(channels):
    page_size = 20
    current_page = 0
    filtered = channels
    
    while True:
        total_pages = max(1, (len(filtered) - 1) // page_size + 1)
        start = current_page * page_size
        end = min(start + page_size, len(filtered))
        
        print(f"\n📺 Каналы ({len(filtered)}) — Стр. {current_page + 1}/{total_pages}:\n")
        
        for i, ch in enumerate(filtered[start:end], start + 1):
            username = f"@{ch['username']}" if ch['username'] != "Private" else "[прив]"
            print(f"  {i:3}. {ch['title'][:30]:<30} {username}")
        
        print("\n💡 Команды:")
        print("   1,3,5   — выбрать каналы по номерам")
        print("   1-10    — выбрать диапазон")
        print("   all     — выбрать все")
        print("   /s слово — поиск по названию")
        print("   /n /p   — след./пред. страница")
        print("   /r      — сбросить поиск")
        print("   0       — назад в меню")
        
        sel = input("\n👉 ").strip()
        
        if sel == "0":
            return "back"
        if sel == "/n" and current_page < total_pages - 1:
            current_page += 1
            continue
        if sel == "/p" and current_page > 0:
            current_page -= 1
            continue
        if sel == "/r":
            filtered, current_page = channels, 0
            continue
        if sel.startswith("/s "):
            results = search_channels(channels, sel[3:])
            if results:
                filtered, current_page = results, 0
            else:
                print("❌ Не найдено")
            continue
        if sel.lower() == 'all':
            return filtered
        
        # Парсинг выбора
        try:
            selected = []
            for part in sel.replace(' ', '').split(','):
                if '-' in part:
                    s, e = map(int, part.split('-'))
                    selected.extend(filtered[i-1] for i in range(s, e+1) if 1 <= i <= len(filtered))
                else:
                    i = int(part)
                    if 1 <= i <= len(filtered):
                        selected.append(filtered[i-1])
            
            if selected:
                print(f"\n✅ Выбрано {len(selected)}")
                return selected
        except ValueError:
            pass
        print("❌ Неверный ввод")


# ============ Progress ============

def save_progress(data, filename):
    with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
        json.dump({
            "timestamp": datetime.now().isoformat(),
            "filename": filename,
            "channels_done": len(data),
            "data": data
        }, f, cls=DateTimeEncoder, indent=2, ensure_ascii=False)


def load_progress():
    if not os.path.exists(PROGRESS_FILE):
        return None
    try:
        with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except:
        return None


def clear_progress():
    if os.path.exists(PROGRESS_FILE):
        os.remove(PROGRESS_FILE)


# ============ Media Download ============

async def download_media(client, msg, channel_name, media_opts):
    if not msg.media:
        return None
    
    # Определяем нужный тип
    if msg.photo and media_opts.get("photo"):
        pass
    elif msg.video and media_opts.get("video"):
        pass
    elif msg.document and media_opts.get("document"):
        pass
    else:
        return None
    
    safe_name = re.sub(r'[^\w\s-]', '', channel_name)[:30]
    media_path = Path(MEDIA_DIR) / safe_name
    media_path.mkdir(parents=True, exist_ok=True)
    
    try:
        filepath = await client.download_media(msg, file=str(media_path))
        return os.path.relpath(filepath) if filepath else None
    except:
        return None


# ============ Channel Scanning ============

async def scan_channel(client, channel, msg_limit, date_filter=None, media_opts=None):
    entity = channel['entity']
    dialog = channel['dialog']
    full_export = msg_limit is None
    media_opts = media_opts or {"photo": False, "video": False, "document": False}
    
    # Подписчики
    subscribers = 0
    try:
        full = await client(GetFullChannelRequest(entity))
        subscribers = full.full_chat.participants_count
    except FloodWaitError as e:
        print(f"\n⏳ Rate limit: {e.seconds}s")
        await asyncio.sleep(e.seconds + 1)
        try:
            full = await client(GetFullChannelRequest(entity))
            subscribers = full.full_chat.participants_count
        except:
            pass
    except:
        pass
    
    # Сообщения
    posts = []
    download_tasks = []
    
    try:
        async for msg in client.iter_messages(entity, limit=msg_limit):
            if date_filter and msg.date.replace(tzinfo=None) < date_filter:
                break
            
            post_data = {
                "id": msg.id,
                "date": msg.date,
                "views": msg.views or 0,
            }
            
            # Текст
            if msg.text:
                post_data["text"] = msg.text if full_export else (
                    msg.text[:1500] + "..." if len(msg.text) > 1500 else msg.text
                )
            
            if full_export:
                post_data["forwards"] = msg.forwards or 0
                post_data["replies"] = msg.replies.replies if msg.replies else 0
            
            # Медиа (сохраняем для параллельной загрузки)
            if any(media_opts.values()) and msg.media:
                post_data["_msg"] = msg
                post_data["_idx"] = len(posts)
            
            posts.append(post_data)
            
    except FloodWaitError as e:
        print(f"\n⏳ Rate limit: {e.seconds}s")
        await asyncio.sleep(e.seconds + 1)
    except Exception as e:
        print(f"⚠️ {e}")
    
    # Параллельная загрузка медиа
    if any(media_opts.values()):
        media_posts = [(p["_idx"], p["_msg"]) for p in posts if "_msg" in p]
        if media_posts:
            tasks = [download_media(client, msg, channel['title'], media_opts) for _, msg in media_posts]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            for (idx, _), result in zip(media_posts, results):
                if isinstance(result, str):
                    posts[idx]["media"] = result
        
        # Очистка временных полей
        for p in posts:
            p.pop("_msg", None)
            p.pop("_idx", None)
    
    return {
        "title": entity.title,
        "username": entity.username or "Private",
        "id": entity.id,
        "subscribers": subscribers,
        "last_active": dialog.date,
        "total_posts": len(posts),
        "messages": posts
    }


async def dump_channels(client, channels, msg_limit, date_filter=None, media_opts=None, filename="tg_dump.json"):
    data = []
    
    with tqdm(total=len(channels), desc="📦 Каналы", unit="ch",
              bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]') as pbar:
        
        for ch in channels:
            pbar.set_postfix_str(ch['title'][:20])
            
            result = await scan_channel(client, ch, msg_limit, date_filter, media_opts)
            data.append(result)
            
            if len(data) % 5 == 0:
                save_progress(data, filename)
            
            pbar.update(1)
            await asyncio.sleep(0.3)
    
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(data, f, cls=DateTimeEncoder, indent=2, ensure_ascii=False)
    
    clear_progress()
    return data


# ============ Unified Dump Flow ============

async def run_dump_flow(client, channels, filename):
    """Единый flow для всех вариантов дампа"""
    result = get_post_limit()
    if result[0] == "back":
        return False
    msg_limit, date_filter = result
    
    media_opts = get_media_option()
    if media_opts == "back":
        return False
    
    if date_filter:
        limit_text = "по дате"
    elif msg_limit:
        limit_text = f"{msg_limit} постов"
    else:
        limit_text = "ВСЕ посты"
    print(f"\n🚀 Дамп {len(channels)} каналов ({limit_text})...\n")
    
    await dump_channels(client, channels, msg_limit, date_filter, media_opts, filename)
    
    print(f"\n✅ Готово! Выгружено {len(channels)} каналов.")
    print(f"📁 Сохранено в {filename}")
    return True


# ============ Authentication ============

async def display_qr_code(client):
    """Показать QR-код для авторизации"""
    print("\n📱 Отсканируйте QR-код в Telegram:")
    print("   Настройки → Устройства → Подключить устройство\n")
    
    from telethon.tl.functions.auth import ExportLoginTokenRequest, ImportLoginTokenRequest, CheckPasswordRequest
    from telethon.tl.types.auth import LoginTokenSuccess, LoginTokenMigrateTo
    from telethon.tl.functions.account import GetPasswordRequest
    from telethon.errors import SessionPasswordNeededError
    import base64
    
    async def handle_2fa():
        """Обработка 2FA после QR-сканирования"""
        password = input("\n🔐 Введите пароль 2FA: ").strip()
        pwd_info = await client(GetPasswordRequest())
        
        import hashlib
        from telethon.password import compute_check
        
        result = await client(CheckPasswordRequest(
            password=compute_check(pwd_info, password)
        ))
        return result
    
    while True:
        try:
            result = await client(ExportLoginTokenRequest(
                api_id=API_ID,
                api_hash=API_HASH,
                except_ids=[]
            ))
            
            if isinstance(result, LoginTokenSuccess):
                print("\n✅ Авторизация успешна!")
                return True
            elif isinstance(result, LoginTokenMigrateTo):
                # Переключение на другой DC
                await client._switch_dc(result.dc_id)
                result = await client(ImportLoginTokenRequest(result.token))
                if isinstance(result, LoginTokenSuccess):
                    print("\n✅ Авторизация успешна!")
                    return True
            
            # Генерируем QR-код
            token_str = base64.urlsafe_b64encode(result.token).decode('utf-8')
            qr_url = f"tg://login?token={token_str}"
            
            qr = qrcode.QRCode(version=1, box_size=1, border=1)
            qr.add_data(qr_url)
            qr.make(fit=True)
            qr.print_ascii(invert=True)
            
            print("\n⏳ Ожидание сканирования... (30 сек)")
            
            await asyncio.sleep(30)
            
        except SessionPasswordNeededError:
            # Требуется 2FA пароль
            print("\n🔒 Аккаунт защищён двухфакторной аутентификацией")
            try:
                await handle_2fa()
                print("\n✅ Авторизация успешна!")
                return True
            except Exception as e:
                print(f"❌ Ошибка 2FA: {e}")
                return False
        except asyncio.CancelledError:
            return False


async def phone_auth(client):
    """Авторизация по номеру телефона"""
    print("\n📞 Введите номер телефона")
    print("   Формат: +79001234567 или +380501234567")
    phone = input("\n👉 Телефон: ").strip()
    
    if not phone:
        return False
    
    await client.send_code_request(phone)
    code = input("📨 Код из Telegram: ").strip()
    
    try:
        await client.sign_in(phone, code)
        print("\n✅ Авторизация успешна!")
        return True
    except Exception as e:
        if "password" in str(e).lower() or "2fa" in str(e).lower():
            password = input("🔐 Введите пароль 2FA: ").strip()
            await client.sign_in(password=password)
            print("\n✅ Авторизация успешна!")
            return True
        else:
            print(f"❌ Ошибка: {e}")
            return False


async def authenticate(client):
    """Выбор метода авторизации"""
    if await client.is_user_authorized():
        return True
    
    print("\n🔐 Выберите способ авторизации:")
    print("   1. 📞 По номеру телефона (+79001234567)")
    print("   2. 📱 QR-код (отсканировать в Telegram)")
    
    choice = input("\n👉 Выбор [1]: ").strip() or "1"
    
    if choice == "2":
        return await display_qr_code(client)
    else:
        return await phone_auth(client)


# ============ Main ============

async def main():
    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
    await client.connect()
    
    print("\n🔐 Подключение к Telegram...")
    
    if not await authenticate(client):
        print("❌ Не удалось авторизоваться")
        await client.disconnect()
        return
    
    try:
        while True:
            choice = show_menu()
            
            if choice == '0':
                print("\n👋 До свидания!")
                break
            
            elif choice == '1':
                print("\n⏳ Загрузка каналов...")
                channels = await channel_cache.get(client)
                await run_dump_flow(client, channels, "tg_dump_all.json")
            
            elif choice == '2':
                print("\n⏳ Загрузка каналов...")
                channels = await channel_cache.get(client)
                selected = await select_channels(channels)
                if selected != "back":
                    await run_dump_flow(client, selected, "tg_dump_selected.json")
            
            elif choice == '3':
                print("\n🔍 Поиск:")
                query = input("👉 Запрос (0=назад): ").strip()
                if query != "0":
                    channels = await channel_cache.get(client)
                    results = search_channels(channels, query)
                    if results:
                        print(f"✅ Найдено {len(results)}")
                        selected = await select_channels(results)
                        if selected != "back":
                            await run_dump_flow(client, selected, "tg_dump_search.json")
                    else:
                        print("❌ Не найдено")
            
            elif choice == '4':
                progress = load_progress()
                if not progress:
                    print("\n❌ Нет сохранённого прогресса")
                else:
                    print(f"\n📂 Прогресс: {progress.get('channels_done', 0)} каналов")
                    if input("👉 Сохранить? (y/n): ").lower() == 'y':
                        with open(progress.get('filename', 'resumed.json'), 'w', encoding='utf-8') as f:
                            json.dump(progress.get('data', []), f, cls=DateTimeEncoder, indent=2, ensure_ascii=False)
                        print("✅ Сохранено")
                    clear_progress()
            
            else:
                print("❌ Неверный выбор")
            
            input("\n⏎ Enter...")
    finally:
        await client.disconnect()


if __name__ == '__main__':
    asyncio.run(main())
