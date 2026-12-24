
import asyncio
import json
import os
import re
import threading
import time

import aiohttp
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

YT_API_KEY = os.getenv("YT_API_KEY", "")
API_SOCIALKIT_YT = "https://socialkit.dev"

ADMIN_ID = 5271199341
CAPTION = "Рад был помочь, @SaveAsTT_bot"

STATS_FILE = "stats.json"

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
        user["username"] = username or user.get(
            "username", "NoUsername"
        )

        user["messages"].append({
            "text": text,
            "time": int(time.time())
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
            flush=True
        )

        if event.text and event.text.startswith("/start"):
            record_start(
                event.from_user.id,
                event.from_user.username
            )
        else:
            record_message(
                event.from_user.id,
                event.from_user.username,
                text
            )

        return await handler(event, data)

dp.message.middleware(LoggingMiddleware())

# ==================== АДМИН-КОМАНДЫ ====================

@dp.message(Command("post"))
async def cmd_post(message: Message, command: CommandObject):
    if not message.from_user or message.from_user.id != ADMIN_ID:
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
                flush=True
            )

    await status_msg.edit_text(
        f"✅ Рассылка завершена!\n"
        f"Доставлено: {sent}\n"
        f"Не доставлено: {failed}"
    )

@dp.message(Command("add_user"))
async def cmd_add_user(message: Message, command: CommandObject):
    if not message.from_user or message.from_user.id != ADMIN_ID:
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

@dp.message(Command("export"))
async def cmd_export(message: Message):
    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    if not os.path.exists(STATS_FILE):
        await message.answer("Файл stats.json ещё не создан.")
        return

    await message.answer_document(
        FSInputFile(STATS_FILE, filename="stats.json"),
        caption="Резервная копия базы пользователей.",
    )

@dp.message(F.document)
async def handle_admin_files(message: Message):
    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    file_name = message.document.file_name or ""

    if file_name != "stats.json":
        await message.answer(
            "Отправь файл stats.json для восстановления базы."
        )
        return

    upload_file = STATS_FILE + ".upload"

    try:
        await bot.download(
            message.document,
            destination=upload_file
        )

        with open(upload_file, "r", encoding="utf-8") as f:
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
        await message.answer(
            f"❌ Ошибка восстановления базы: {e}"
        )

    finally:
        if os.path.exists(upload_file):
            os.remove(upload_file)

# ==================== TIKTOK API ====================

async def fetch_tiktok_media(
    session: aiohttp.ClientSession,
    url: str
) -> dict:

    # 1. TikWM
    try:
        async with AsyncSession(
            impersonate="chrome",
            timeout=15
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
                        and (
                            hd_size == 0
                            or hd_size <= FAST_HD_LIMIT
                        )
                    ):
                        video = d.get("hdplay")
                    else:
                        video = d.get("play") or d.get("hdplay")

                    if video and video.startswith("/"):
                        video = "https://www.tikwm.com" + video

                    if video or d.get("images"):
                        return {
                            "images": d.get("images"),
                            "video": video
                        }

            print(
                f"[WARN] TikWM status={resp.status_code}",
                flush=True
            )

    except Exception as e:
        print(
            f"[WARN] TikWM: {type(e).__name__}: {e}",
            flush=True
        )

    # 2. LoveTik
    api_timeout = aiohttp.ClientTimeout(
        total=15,
        sock_connect=8,
        sock_read=10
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
            timeout=api_timeout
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
                    None
                )

                if not video and links:
                    video = links[0].get("a")

                if video:
                    return {
                        "images": None,
                        "video": video
                    }

            print(
                f"[WARN] LoveTik status={resp.status}",
                flush=True
            )

    except Exception as e:
        print(
            f"[WARN] LoveTik: {type(e).__name__}: {e}",
            flush=True
        )

    raise ValueError(
        "Не удалось получить ссылку на медиа TikTok ни от одного API"
    )

# ==================== YOUTUBE API ====================

def extract_yt_id(url: str):
    match = re.search(
        r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})",
        url
    )

    return match.group(1) if match else None

async def fetch_youtube_media(session: aiohttp.ClientSession, url: str) -> str:
    if not YT_API_KEY:
        raise ValueError("Не задан YT_API_KEY в переменных окружения")

    api_timeout = aiohttp.ClientTimeout(total=25, sock_connect=8, sock_read=20)
    headers_sk = {
        **HEADERS,
        "x-access-key": YT_API_KEY,
        "Content-Type": "application/json",
    }

    async with session.get(
        API_SOCIALKIT_YT,
        params={"url": url, "format": "mp4", "quality": "720p"},
        headers=headers_sk,
        timeout=api_timeout,
    ) as resp:
        if resp.status != 200:
            body = await resp.text()
            print(f"[YT WARN] SocialKit status={resp.status} body={body[:150]}", flush=True)
            raise ValueError(f"Ошибка API YouTube: HTTP {resp.status}")

        res = await resp.json(content_type=None)
        if not res.get("success", True):
            raise ValueError(res.get("error") or "SocialKit вернул ошибку")

        data = res.get("data") or res
        video_url = (
            data.get("download_url")
            or data.get("downloadUrl")
            or data.get("url")
        )
        if not video_url:
            print(f"[YT WARN] Неожиданный ответ SocialKit: {str(res)[:200]}", flush=True)
            raise ValueError("Не удалось найти ссылку на видео в ответе API")

        return video_url


# ==================== УНИВЕРСАЛЬНАЯ ОТПРАВКА ВИДЕО ====================

async def send_video_from_url(
    session: aiohttp.ClientSession,
    message: Message,
    status_msg: Message,
    video_url: str,
    filename: str,
):

    await status_msg.edit_text(
        "Почти готово, отправляю..."
    )

    # Сначала пробуем отправить видео напрямую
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
            f"[SEND] Прямая отправка не сработала "
            f"({type(e).__name__}), скачиваю на сервер...",
            flush=True
        )

    # Если Telegram не смог загрузить URL — скачиваем сами
    dl_timeout = aiohttp.ClientTimeout(
        total=90,
        sock_connect=10,
        sock_read=20
    )

    async with session.get(
        video_url,
        timeout=dl_timeout
    ) as r:

        r.raise_for_status()

        content_length = r.headers.get("Content-Length")

        if (
            content_length
            and int(content_length) > MAX_TELEGRAM_SIZE
        ):
            await status_msg.edit_text(
                f"Видео весит "
                f"{int(content_length) / (1024 * 1024):.1f} МБ — "
                "больше лимита Telegram."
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
        f"[SEND] video_bytes={size_mb:.1f} MB",
        flush=True
    )

    await status_msg.edit_text(
        f"Отправляю файл ({size_mb:.1f} МБ)..."
    )

    video_file = BufferedInputFile(
        video_bytes,
        filename=filename
    )

    await bot.send_video(
        chat_id=message.chat.id,
        video=video_file,
        caption=CAPTION,
        request_timeout=120,
    )

    await status_msg.delete()

# ==================== ОСНОВНЫЕ ХЕНДЛЕРЫ ====================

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

@dp.message(Command("stats"))
async def cmd_stats(message: Message):

    if not message.from_user or message.from_user.id != ADMIN_ID:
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
                    text=(
                        f"@{users[uid].get('username', 'NoUsername')} "
                        f"({uid})"
                    ),
                    callback_data=f"view_{uid}",
                )
            ]
            for uid in user_ids
        ]
    )

    await message.answer(
        text,
        reply_markup=kb if user_ids else None
    )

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
            show_alert=True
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
            headers=HEADERS
        ) as session:

            info = await fetch_tiktok_media(
                session,
                url
            )

            images = info.get("images")

            if images:
                await status_msg.edit_text(
                    "Ещё чуть-чуть..."
                )

                photos = images[:10]

                img_timeout = aiohttp.ClientTimeout(
                    total=30,
                    sock_connect=8,
                    sock_read=15
                )

                for i, img_url in enumerate(photos):

                    async with session.get(
                        img_url,
                        timeout=img_timeout
                    ) as r:

                        r.raise_for_status()
                        img_bytes = await r.read()

                    photo_file = BufferedInputFile(
                        img_bytes,
                        filename=f"tiktok_{i}.jpg"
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

            video_url = info.get("video")

            if not video_url:
                raise ValueError(
                    "Пустая ссылка на видео"
                )

            await send_video_from_url(
                session,
                message,
                status_msg,
                video_url,
                "tiktok_video.mp4"
            )

    except Exception as e:

        print(
            f"[TT ERROR] {type(e).__name__}: {e}",
            flush=True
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

        elif "50 мб" in reason or "too big" in reason:
            msg = (
                "Видео слишком большое для Telegram "
                "(лимит 50 МБ)."
            )

        elif "403" in reason or "forbidden" in reason:
            msg = (
                "Источник блокирует прямую загрузку (403). "
                "Попробуй ещё раз."
            )

        else:
            msg = (
                f"Не удалось загрузить видео: "
                f"{type(e).__name__}"
            )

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
        async with aiohttp.ClientSession(
            headers=HEADERS
        ) as session:

            video_url = await fetch_youtube_media(
                session,
                url
            )

            await send_video_from_url(
                session,
                message,
                status_msg,
                video_url,
                "youtube_video.mp4"
            )

    except Exception as e:

        print(
            f"[YT ERROR] {type(e).__name__}: {e}",
            flush=True
        )

        reason = str(e).lower()

        if "50 мб" in reason or "too big" in reason:
            msg = (
                "Видео больше 50 МБ "
                "(лимит Telegram) — загрузить не получится."
            )

        elif (
            isinstance(e, asyncio.TimeoutError)
            or "timeout" in reason
        ):
            msg = (
                "Слишком долгая загрузка с YouTube. "
                "Попробуй ещё раз через минуту."
            )

        else:
            msg = (
                "Не удалось скачать видео с YouTube. "
                "Попробуй позже или проверь другую ссылку."
            )

        try:
            await status_msg.edit_text(msg)
        except Exception:
            await message.answer(msg)

# ==================== ЗАПУСК БОТА ====================

async def main():

    print(
        "Bot (TikTok + YouTube API, aiogram 3) is running...",
        flush=True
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
