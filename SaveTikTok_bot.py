
import asyncio
import json
import os
import re
import tempfile
import time
import threading

import aiohttp
import yt_dlp

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from curl_cffi.requests import AsyncSession

# ==================== НАСТРОЙКИ ====================

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN!")

ADMIN_ID = 5271199341

CAPTION = "Рад был помочь, @SaveAsTT_bot"

STATS_FILE = "stats.json"
COOKIES_FILE = "cookies.txt"

MAX_TELEGRAM_SIZE = 50 * 1024 * 1024
FAST_HD_LIMIT = 20 * 1024 * 1024

API_TIKWM = "https://www.tikwm.com/api/"
API_LOVETIK = "https://lovetik.com/api/ajax/search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

bot = Bot(token=TOKEN)
dp = Dispatcher()

stats_lock = threading.Lock()

# ==================== СТАТИСТИКА ====================

def load_stats():
    if not os.path.exists(STATS_FILE):
        return {"users": {}, "total_messages": 0}

    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        data.setdefault("users", {})
        data.setdefault("total_messages", 0)

        return data

    except Exception as e:
        print(f"[STATS ERROR] {e}", flush=True)
        return {"users": {}, "total_messages": 0}

def save_stats(data):
    temp_file = STATS_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    os.replace(temp_file, STATS_FILE)

def record_message(user_id, username, text):
    with stats_lock:
        data = load_stats()
        uid = str(user_id)

        if uid not in data["users"]:
            data["users"][uid] = {
                "username": username or "NoUsername",
                "started": False,
                "messages": [],
            }

        user = data["users"][uid]
        user["username"] = username or user.get("username", "NoUsername")

        user["messages"].append({
            "text": text,
            "time": int(time.time()),
        })

        user["messages"] = user["messages"][-50:]

        data["total_messages"] += 1

        save_stats(data)

def record_start(user_id, username):
    with stats_lock:
        data = load_stats()
        uid = str(user_id)

        if uid not in data["users"]:
            data["users"][uid] = {
                "username": username or "NoUsername",
                "started": False,
                "messages": [],
            }

        data["users"][uid]["started"] = True

        save_stats(data)

# ==================== MIDDLEWARE ====================

class LoggingMiddleware(BaseMiddleware):

    async def __call__(self, handler, event: Message, data: dict):

        if not event.from_user:
            return await handler(event, data)

        username = event.from_user.username or "NoUsername"
        text = event.text or f"[{event.content_type}]"

        print(
            f"[LOG] @{username} ({event.from_user.id}): {text}",
            flush=True,
        )

        if event.text and event.text.startswith("/start"):
            record_start(
                event.from_user.id,
                event.from_user.username,
            )
        else:
            record_message(
                event.from_user.id,
                event.from_user.username,
                text,
            )

        return await handler(event, data)

dp.message.middleware(LoggingMiddleware())

# ==================== АДМИН: РАССЫЛКА ====================

@dp.message(Command("post"))
async def cmd_post(message: Message, command: CommandObject):

    if message.from_user.id != ADMIN_ID:
        return

    post_text = (command.args or "").strip()

    if not post_text:
        await message.answer(
            "Напиши текст поста после команды.\n\n"
            "Пример:\n"
            "<code>/post 🚀 Вышло обновление!</code>",
            parse_mode="HTML",
        )
        return

    data = load_stats()
    user_ids = list(data.get("users", {}).keys())

    if not user_ids:
        await message.answer("В базе пока нет пользователей.")
        return

    status_msg = await message.answer(
        f"Начинаю рассылку ({len(user_ids)} польз.)..."
    )

    sent = 0
    failed = 0

    for uid in user_ids:
        try:
            await bot.send_message(
                chat_id=int(uid),
                text=post_text,
                parse_mode="HTML",
            )

            sent += 1
            await asyncio.sleep(0.05)

        except TelegramForbiddenError:
            failed += 1

        except Exception as e:
            failed += 1
            print(
                f"[POST WARN] Не удалось отправить {uid}: {e}",
                flush=True,
            )

    await status_msg.edit_text(
        f"✅ Рассылка завершена!\n"
        f"Доставлено: {sent}\n"
        f"Не доставлено: {failed}"
    )

# ==================== АДМИН: ДОБАВИТЬ ПОЛЬЗОВАТЕЛЯ ====================

@dp.message(Command("add_user"))
async def cmd_add_user(message: Message, command: CommandObject):

    if message.from_user.id != ADMIN_ID:
        return

    raw = (command.args or "").strip()

    if not raw.isdigit():
        await message.answer(
            "Укажи числовой Telegram ID.\n"
            "Пример: <code>/add_user 123456789</code>",
            parse_mode="HTML",
        )
        return

    record_start(int(raw), "AddedManually")

    await message.answer(
        f"✅ Пользователь <code>{raw}</code> добавлен в базу.",
        parse_mode="HTML",
    )

# ==================== АДМИН: ЭКСПОРТ БАЗЫ ====================

@dp.message(Command("export"))
async def cmd_export(message: Message):

    if message.from_user.id != ADMIN_ID:
        return

    if not os.path.exists(STATS_FILE):
        await message.answer("Файл stats.json ещё не создан.")
        return

    await message.answer_document(
        FSInputFile(STATS_FILE, filename="stats.json"),
        caption="Резервная копия базы пользователей.",
    )

# ==================== АДМИН: ЗАГРУЗКА ФАЙЛОВ ====================

@dp.message(F.document)
async def handle_admin_files(message: Message):

    if message.from_user.id != ADMIN_ID:
        return

    file_name = message.document.file_name or ""

    # Восстановление базы
    if file_name == "stats.json":

        await bot.download(
            message.document,
            destination=STATS_FILE + ".upload",
        )

        try:
            with open(STATS_FILE + ".upload", "r", encoding="utf-8") as f:
                data = json.load(f)

            if not isinstance(data.get("users"), dict):
                raise ValueError("Некорректная база пользователей")

            data.setdefault("total_messages", 0)

            with stats_lock:
                save_stats(data)

            await message.answer(
                f"✅ База восстановлена!\n"
                f"Пользователей: {len(data['users'])}"
            )

        except Exception as e:
            await message.answer(f"❌ Ошибка восстановления базы: {e}")

        finally:
            if os.path.exists(STATS_FILE + ".upload"):
                os.remove(STATS_FILE + ".upload")

        return

    # Загрузка cookies
    if file_name.endswith(".txt"):

        await bot.download(
            message.document,
            destination=COOKIES_FILE,
        )

        with open(
            COOKIES_FILE,
            "r",
            encoding="utf-8",
            errors="ignore",
        ) as f:
            content = f.read().replace("\r\n", "\n")

        if content.lstrip().startswith(("[", "{")):
            os.remove(COOKIES_FILE)

            await message.answer(
                "❌ Внутри файла JSON, а нужен Netscape!\n"
                "Выбери формат Netscape HTTP Cookie File."
            )
            return

        if not content.startswith("# Netscape HTTP Cookie File"):
            content = "# Netscape HTTP Cookie File\n" + content

        with open(
            COOKIES_FILE,
            "w",
            encoding="utf-8",
            newline="\n",
        ) as f:
            f.write(content)

        await message.answer(
            f"✅ Файл «{file_name}» сохранён как cookies.txt!"
        )

        return

    await message.answer(
        "Отправь stats.json (база) или .txt (cookies Netscape)."
    )

# ==================== TIKTOK: ПОЛУЧЕНИЕ МЕДИА ====================

async def fetch_tiktok_media(
    session: aiohttp.ClientSession,
    url: str,
) -> dict:

    # 1. TikWM
    try:
        async with AsyncSession(
            impersonate="chrome",
            timeout=15,
        ) as c_sess:

            resp = await c_sess.get(
                API_TIKWM,
                params={"url": url, "hd": 1},
                headers={
                    "Accept": "application/json, text/plain, */*",
                    "Origin": "https://www.tikwm.com",
                    "Referer": "https://www.tikwm.com/",
                },
            )

            if resp.status_code == 200:

                res = resp.json()

                if res.get("code") == 0 and res.get("data"):

                    d = res["data"]

                    hd_size = d.get("hd_size") or 0

                    if (
                        d.get("hdplay")
                        and (hd_size == 0 or hd_size <= FAST_HD_LIMIT)
                    ):
                        video = d.get("hdplay")
                    else:
                        video = d.get("play") or d.get("hdplay")

                    if video and video.startswith("/"):
                        video = "https://www.tikwm.com" + video

                    if video or d.get("images"):
                        return {
                            "images": d.get("images"),
                            "video": video,
                        }

            print(
                f"[WARN] TikWM status={resp.status_code}",
                flush=True,
            )

    except Exception as e:
        print(
            f"[WARN] TikWM: {type(e).__name__}: {e}",
            flush=True,
        )

    # 2. LoveTik
    api_timeout = aiohttp.ClientTimeout(
        total=15,
        sock_connect=8,
        sock_read=10,
    )

    try:
        headers_lovetik = {
            **HEADERS,
            "Origin": "https://lovetik.com",
            "Referer": "https://lovetik.com/",
            "X-Requested-With": "XMLHttpRequest",
        }

        async with session.get(
            "https://lovetik.com/",
            headers=HEADERS,
            timeout=api_timeout,
        ):
            pass

        async with session.post(
            API_LOVETIK,
            data={"query": url},
            headers=headers_lovetik,
            timeout=api_timeout,
        ) as resp:

            body = await resp.text()

            if resp.status == 200 and body.lstrip().startswith("{"):

                res = json.loads(body)
                links = res.get("links") or []

                video = next(
                    (
                        x["a"]
                        for x in links
                        if x.get("t") == "MP4" and x.get("a")
                    ),
                    None,
                )

                if not video and links:
                    video = links[0].get("a")

                if video:
                    return {
                        "images": None,
                        "video": video,
                    }

            print(
                f"[WARN] LoveTik status={resp.status}",
                flush=True,
            )

    except Exception as e:
        print(
            f"[WARN] LoveTik: {type(e).__name__}: {e}",
            flush=True,
        )

    # 3. yt-dlp
    def _ytdlp_tt():

        opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "best[ext=mp4]/best",
        }

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return info.get("url")

    try:
        video = await asyncio.to_thread(_ytdlp_tt)

        if video:
            return {
                "images": None,
                "video": video,
            }

    except Exception as e:
        print(
            f"[WARN] yt-dlp TT: {type(e).__name__}: {e}",
            flush=True,
        )

    raise ValueError(
        "Не удалось получить ссылку на медиа ни от одного API"
    )

# ==================== YOUTUBE: СКАЧИВАНИЕ ====================

def download_youtube_sync(url: str, tmp_dir: str):
    out_tmpl = os.path.join(tmp_dir, "yt_video.%(ext)s")

    # Две конфигурации: 1) android_vr/tv без куков (не требуют JS-рантайм)
    # 2) стандартный клиент с куками (если видео требует вход в аккаунт)
    attempts = [
        {
            "extractor_args": {"youtube": {"player_client": ["android_vr", "tv"]}},
            "use_cookies": False,
        },
        {
            "extractor_args": {"youtube": {"player_client": ["web", "mweb"]}},
            "use_cookies": True,
        },
    ]

    last_error = None

    for cfg in attempts:
        ydl_opts = {
            "format": "best[ext=mp4][acodec!=none][vcodec!=none]/best[acodec!=none][vcodec!=none]/best",
            "outtmpl": out_tmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "max_filesize": MAX_TELEGRAM_SIZE,
            "extractor_args": cfg["extractor_args"],
        }

        if cfg["use_cookies"] and os.path.exists(COOKIES_FILE):
            ydl_opts["cookiefile"] = COOKIES_FILE

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    continue

                if info.get("is_live"):
                    return None, "Прямые трансляции скачать нельзя."

                approx_size = info.get("filesize") or info.get("filesize_approx") or 0
                if approx_size and approx_size > MAX_TELEGRAM_SIZE:
                    size_mb = approx_size / (1024 * 1024)
                    return None, f"Видео весит ~{size_mb:.1f} МБ — больше лимита Telegram (50 МБ)."

                ydl.download([url])

            files = os.listdir(tmp_dir)
            if files:
                file_path = os.path.join(tmp_dir, files[0])
                if os.path.getsize(file_path) > MAX_TELEGRAM_SIZE:
                    return None, "Видео больше 50 МБ (лимит Telegram)."
                return file_path, None

        except Exception as e:
            last_error = e
            print(f"[YT ATTEMPT WARN] {cfg['extractor_args']}: {e}", flush=True)

    if last_error:
        raise last_error

    return None, "Видео превышает лимит 50 МБ или недоступно для скачивания."



# ==================== START ====================

@dp.message(CommandStart())
async def cmd_start(message: Message):

    await message.answer(
        "Привет!\n\n"
        "Отправь ссылку на видео или фото из TikTok либо "
        "на видео / Shorts из YouTube — и через пару секунд "
        "оно будет у тебя.\n\n"
        "⚠️ Важно: видео тяжелее 50 МБ загрузить не получится "
        "(лимит Telegram)."
    )

# ==================== СТАТИСТИКА ====================

@dp.message(Command("stats"))
async def cmd_stats(message: Message):

    if message.from_user.id != ADMIN_ID:
        return

    data = load_stats()
    users = data["users"]

    total_users = len(users)

    started_users = sum(
        1 for u in users.values()
        if u.get("started")
    )

    total_msgs = data.get("total_messages", 0)

    text = (
        f"📊 Статистика бота\n\n"
        f"👥 Всего пользователей: {total_users}\n"
        f"✅ Из них нажали /start: {started_users}\n"
        f"💬 Всего сообщений: {total_msgs}\n\n"
        f"Выбери пользователя:"
    )

    user_ids = list(users.keys())[:10]

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"@{users[uid].get('username', 'NoUsername')} ({uid})",
                    callback_data=f"view_{uid}",
                )
            ]
            for uid in user_ids
        ]
    )

    await message.answer(
        text,
        reply_markup=kb if user_ids else None,
    )

# ==================== ПРОСМОТР ПОЛЬЗОВАТЕЛЯ ====================

@dp.callback_query(F.data.startswith("view_"))
async def view_user(call: CallbackQuery):

    if call.from_user.id != ADMIN_ID:
        await call.answer()
        return

    uid = call.data.split("_", 1)[1]

    data = load_stats()
    user = data["users"].get(uid)

    if not user:
        await call.answer(
            "Пользователь не найден",
            show_alert=True,
        )
        return

    msgs = user.get("messages", [])[-20:]

    text = (
        f"👤 @{user.get('username', 'NoUsername')} (ID: {uid})\n"
        f"Нажимал /start: "
        f"{'Да' if user.get('started') else 'Нет'}\n\n"
        f"Последние сообщения:\n"
    )

    for m in msgs:
        text += f"• {m.get('text', '')}\n"

    await call.message.edit_text(text[:4000])
    await call.answer()

# ==================== TIKTOK HANDLER ====================

@dp.message(
    F.text.regexp(
        r"https?://(?:(?:www|vm|vt)\.)?tiktok\.com\S+"
    )
)
async def handle_tiktok(message: Message):

    match = re.search(r"https?://\S+", message.text)

    if not match:
        return

    url = match.group(0).strip()

    status_msg = await message.reply("Загружаю...")

    try:

        async with aiohttp.ClientSession(
            headers=HEADERS,
        ) as session:

            info = await fetch_tiktok_media(session, url)

            images = info.get("images")

            # Фотографии TikTok
            if images:

                await status_msg.edit_text("Ещё чуть-чуть...")

                photos = images[:10]

                img_timeout = aiohttp.ClientTimeout(
                    total=30,
                    sock_connect=8,
                    sock_read=15,
                )

                for i, img_url in enumerate(photos):

                    async with session.get(
                        img_url,
                        timeout=img_timeout,
                    ) as r:

                        r.raise_for_status()
                        img_bytes = await r.read()

                    photo_file = BufferedInputFile(
                        img_bytes,
                        filename=f"tiktok_{i}.jpg",
                    )

                    caption = (
                        CAPTION
                        if i == len(photos) - 1
                        else None
                    )

                    await bot.send_photo(
                        chat_id=message.chat.id,
                        photo=photo_file,
                        caption=caption,
                    )

                await status_msg.delete()
                return

            # Видео TikTok
            video_url = info.get("video")

            if not video_url:
                raise ValueError("Пустая ссылка на видео")

            print(
                f"[TT] video_url={video_url[:120]}...",
                flush=True,
            )

            await status_msg.edit_text(
                "Почти готово, отправляю..."
            )

            # Прямая отправка
            try:

                await bot.send_video(
                    chat_id=message.chat.id,
                    video=video_url,
                    caption=CAPTION,
                    request_timeout=10,
                )

                await status_msg.delete()
                return

            except Exception as e:

                print(
                    f"[TT] Прямая отправка не сработала: "
                    f"{type(e).__name__}: {e}",
                    flush=True,
                )

            # Скачивание на сервер
            dl_timeout = aiohttp.ClientTimeout(
                total=90,
                sock_connect=10,
                sock_read=20,
            )

            async with session.get(
                video_url,
                timeout=dl_timeout,
            ) as r:

                r.raise_for_status()

                cl = r.headers.get("Content-Length")

                if cl and int(cl) > MAX_TELEGRAM_SIZE:

                    await status_msg.edit_text(
                        f"Видео весит {int(cl) / (1024 * 1024):.1f} МБ — "
                        "больше лимита Telegram (50 МБ)."
                    )
                    return

                chunks = []
                total = 0

                async for chunk in r.content.iter_chunked(65536):

                    total += len(chunk)

                    if total > MAX_TELEGRAM_SIZE:

                        await status_msg.edit_text(
                            "Видео больше 50 МБ (лимит Telegram)."
                        )
                        return

                    chunks.append(chunk)

            video_bytes = b"".join(chunks)

            size_mb = len(video_bytes) / (1024 * 1024)

            print(
                f"[TT] video_bytes={size_mb:.1f} MB",
                flush=True,
            )

            await status_msg.edit_text(
                f"Отправляю файл ({size_mb:.1f} МБ)..."
            )

            video_file = BufferedInputFile(
                video_bytes,
                filename="tiktok_video.mp4",
            )

            await bot.send_video(
                chat_id=message.chat.id,
                video=video_file,
                caption=CAPTION,
                request_timeout=120,
            )

            await status_msg.delete()

    except Exception as e:

        print(
            f"[TT ERROR] {type(e).__name__}: {e}",
            flush=True,
        )

        reason = str(e).lower()

        if (
            isinstance(e, asyncio.TimeoutError)
            or "timeout" in reason
            or "timed out" in reason
        ):

            msg = (
                "Слишком долгая загрузка (таймаут). "
                "Видео тяжёлое или TikTok тормозит — "
                "попробуй ещё раз через минуту."
            )

        elif "too big" in reason or "file is too big" in reason:

            msg = "Видео слишком большое для Telegram (лимит 50 МБ)."

        elif "403" in reason or "forbidden" in reason:

            msg = "Источник блокирует прямую загрузку (403). Попробуй ещё раз."

        else:

            msg = f"Не удалось загрузить видео: {type(e).__name__}"

        try:
            await status_msg.edit_text(msg)
        except Exception:
            await message.answer(msg)

# ==================== YOUTUBE HANDLER ====================

@dp.message(
    F.text.regexp(
        r"https?://(?:(?:www|m)\.)?"
        r"(?:youtube\.com/(?:watch\?[^\s]*v=|shorts/)|youtu\.be/)\S+"
    )
)
async def handle_youtube(message: Message):

    match = re.search(r"https?://\S+", message.text)

    if not match:
        return

    url = match.group(0).strip()

    status_msg = await message.reply(
        "Загружаю с YouTube..."
    )

    try:

        with tempfile.TemporaryDirectory() as tmp_dir:

            file_path, err = await asyncio.to_thread(
                download_youtube_sync,
                url,
                tmp_dir,
            )

            if err or not file_path:

                await status_msg.edit_text(
                    err or "Не удалось скачать видео с YouTube."
                )
                return

            size_mb = os.path.getsize(file_path) / (1024 * 1024)

            print(
                f"[YT] file={size_mb:.1f} MB",
                flush=True,
            )

            await status_msg.edit_text(
                f"Отправляю видео ({size_mb:.1f} МБ)..."
            )

            video_file = FSInputFile(
                file_path,
                filename="youtube_video.mp4",
            )

            await bot.send_video(
                chat_id=message.chat.id,
                video=video_file,
                caption=CAPTION,
                request_timeout=180,
            )

            await status_msg.delete()

    except Exception as e:

        print(
            f"[YT ERROR] {type(e).__name__}: {e}",
            flush=True,
        )

        reason = str(e).lower()

        if (
            "sign in" in reason
            or "confirm you’re not a bot" in reason
            or "confirm you're not a bot" in reason
        ):

            msg = (
                "YouTube временно отклонил запрос сервера. "
                "Попробуй позже."
            )

        elif (
            "too big" in reason
            or "larger than max-filesize" in reason
        ):

            msg = (
                "Видео больше 50 МБ "
                "(лимит Telegram) — загрузить не получится."
            )

        else:

            msg = (
                "Не удалось скачать видео с YouTube. "
                "Возможно, оно длиннее лимита 50 МБ или недоступно."
            )

        try:
            await status_msg.edit_text(msg)
        except Exception:
            await message.answer(msg)

# ==================== ЗАПУСК БОТА ====================

async def main():

    print(
        "Bot (TikTok + YouTube, aiogram 3) is running...",
        flush=True,
    )

    try:
        await dp.start_polling(bot)

    finally:
        await bot.session.close()

if __name__ == "__main__":

    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("Bot stopped.")
