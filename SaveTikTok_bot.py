import asyncio
import json
import os
import re
import time

import aiohttp
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

TOKEN = os.getenv("BOT_TOKEN")
YT_API_KEY = os.getenv("YT_API_KEY", "")  # Опционально: ключ для резервного API (например, SocialKit)
CAPTION = "Рад был помочь, @SaveAsTT_bot"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

# Эндпоинты TikTok
API_TIKWM = "https://tikwm.com"
API_LOVETIK = "https://lovetik.com"

# Эндпоинты YouTube (Cobalt tracker + резервный API)
COBALT_INSTANCES_URL = "https://cobalt.directory"
API_SOCIALKIT_YT = "https://api.socialkit.dev/youtube/download"

bot = Bot(token=TOKEN)
dp = Dispatcher()

ADMIN_ID = 5271199341
STATS_FILE = "stats.json"

MAX_TELEGRAM_SIZE = 50 * 1024 * 1024
FAST_HD_LIMIT = 20 * 1024 * 1024


def load_stats():
    if not os.path.exists(STATS_FILE):
        return {"users": {}, "total_messages": 0}
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            data.setdefault("users", {})
            data.setdefault("total_messages", 0)
            return data
    except Exception:
        return {"users": {}, "total_messages": 0}


def save_stats(data):
    with open(STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def record_message(user_id, username, text):
    data = load_stats()
    uid = str(user_id)
    if uid not in data["users"]:
        data["users"][uid] = {
            "username": username or "NoUsername",
            "started": False,
            "messages": [],
        }
    data["users"][uid]["messages"].append({"text": text, "time": int(time.time())})
    data["users"][uid]["messages"] = data["users"][uid]["messages"][-50:]
    data["total_messages"] += 1
    save_stats(data)


def record_start(user_id, username):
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


class LoggingMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data: dict):
        username = event.from_user.username or "NoUsername"
        text = event.text or f"[{event.content_type}]"
        print(f"[LOG] @{username} ({event.from_user.id}): {text}", flush=True)

        if event.text and event.text.startswith("/start"):
            record_start(event.from_user.id, event.from_user.username)
        else:
            record_message(event.from_user.id, event.from_user.username, text)

        return await handler(event, data)


dp.message.middleware(LoggingMiddleware())


# ==================== КОМАНДА РАССЫЛКИ ДЛЯ АДМИНА ====================
@dp.message(Command("post"))
async def cmd_post(message: Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID:
        return

    post_text = (command.args or "").strip()
    if not post_text:
        await message.answer("Напиши текст поста после команды /post")
        return

    data = load_stats()
    user_ids = list(data.get("users", {}).keys())
    if not user_ids:
        await message.answer("В базе пока нет пользователей для рассылки.")
        return

    status_msg = await message.answer(f"Начинаю рассылку ({len(user_ids)} польз.)...")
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
            print(f"[POST WARN] Не удалось отправить {uid}: {e}", flush=True)

    await status_msg.edit_text(
        f"✅ Рассылка завершена!\n"
        f"Доставлено: {sent}\n"
        f"Не доставлено: {failed}"
    )


# ==================== TIKTOK API ====================
API_TIKLYDOWN = "https://eu.org"


async def fetch_tiktok_media(session: aiohttp.ClientSession, url: str) -> dict:
    api_timeout = aiohttp.ClientTimeout(total=15, sock_connect=8, sock_read=10)
    tikwm_headers = {
        **HEADERS,
        "Origin": "https://www.tikwm.com",
        "Referer": "https://www.tikwm.com/",
    }

    # 1) TikWM (GET, а при 403 пробуем POST)
    for method in ("GET", "POST"):
        try:
            req = (
                session.get(API_TIKWM, params={"url": url, "hd": 1}, headers=tikwm_headers, timeout=api_timeout)
                if method == "GET"
                else session.post(API_TIKWM, data={"url": url, "hd": 1}, headers=tikwm_headers, timeout=api_timeout)
            )
            async with req as resp:
                if resp.status == 200:
                    res = await resp.json(content_type=None)
                    if res.get("code") == 0 and res.get("data"):
                        d = res["data"]
                        hd_size = d.get("hd_size") or 0
                        if d.get("hdplay") and (hd_size == 0 or hd_size <= FAST_HD_LIMIT):
                            video = d.get("hdplay")
                        else:
                            video = d.get("play") or d.get("hdplay")
                        if video and video.startswith("/"):
                            video = "https://www.tikwm.com" + video
                        if video or d.get("images"):
                            return {"images": d.get("images"), "video": video}
                print(f"[WARN] TikWM ({method}) status={resp.status}", flush=True)
        except Exception as e:
            print(f"[WARN] TikWM ({method}): {type(e).__name__}: {e}", flush=True)

    # 2) LoveTik (сначала прогреваем сессию GET-запросом, чтобы получить куки)
    try:
        headers_lovetik = {
            **HEADERS,
            "Origin": "https://lovetik.com",
            "Referer": "https://lovetik.com/",
            "X-Requested-With": "XMLHttpRequest",
        }
        async with session.get("https://lovetik.com/", headers=HEADERS, timeout=api_timeout):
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
                video = next((x["a"] for x in links if x.get("t") == "MP4" and x.get("a")), None)
                if not video and links:
                    video = links[0].get("a")
                if video:
                    return {"images": None, "video": video}
            print(f"[WARN] LoveTik status={resp.status} body={body[:100]}", flush=True)
    except Exception as e:
        print(f"[WARN] LoveTik: {type(e).__name__}: {e}", flush=True)

    # 3) Резервный TiklyDown API
    try:
        async with session.get(
            API_TIKLYDOWN,
            params={"url": url},
            headers=HEADERS,
            timeout=api_timeout,
        ) as resp:
            if resp.status == 200:
                res = await resp.json(content_type=None)
                images = res.get("images")
                if images:
                    img_urls = [img["url"] if isinstance(img, dict) else img for img in images]
                    return {"images": img_urls, "video": None}
                vid = res.get("video") or {}
                video = vid.get("noWatermark") or vid.get("watermark")
                if video:
                    return {"images": None, "video": video}
            print(f"[WARN] TiklyDown status={resp.status}", flush=True)
    except Exception as e:
        print(f"[WARN] TiklyDown: {type(e).__name__}: {e}", flush=True)

    raise ValueError("Не удалось получить ссылку на медиа ни от одного API")



# ==================== YOUTUBE API (ПО АНАЛОГИИ С TIKTOK) ====================
async def fetch_youtube_media(session: aiohttp.ClientSession, url: str) -> str:
    api_timeout = aiohttp.ClientTimeout(total=15, sock_connect=6, sock_read=10)

    # 1) Получаем список актуальных публичных инстансов Cobalt без ключа
    instances = []
    try:
        async with session.get(COBALT_INSTANCES_URL, timeout=api_timeout) as resp:
            if resp.status == 200:
                raw = await resp.json(content_type=None)
                items = raw if isinstance(raw, list) else raw.get("instances", [])
                for item in items:
                    if isinstance(item, str):
                        instances.append(item.rstrip("/"))
                    elif isinstance(item, dict):
                        services = item.get("services") or {}
                        # Берём узлы, где заявлена поддержка YouTube (или список сервисов не указан)
                        if not services or services.get("youtube") is True:
                            api_url = item.get("url") or item.get("api")
                            if api_url:
                                if not api_url.startswith("http"):
                                    proto = item.get("protocol", "https")
                                    api_url = f"{proto}://{api_url}"
                                instances.append(api_url.rstrip("/"))
    except Exception as e:
        print(f"[YT WARN] Список Cobalt недоступен: {type(e).__name__}: {e}", flush=True)

    cobalt_headers = {
        **HEADERS,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {
        "url": url,
        "videoQuality": "720",
        "youtubeVideoCodec": "h264",
        "filenameStyle": "basic",
    }

    # Перебираем до 5 рабочих инстансов Cobalt
    for base_url in instances[:5]:
        try:
            async with session.post(
                f"{base_url}/",
                json=payload,
                headers=cobalt_headers,
                timeout=api_timeout,
            ) as resp:
                if resp.status == 200:
                    res = await resp.json(content_type=None)
                    status = res.get("status")
                    if status in ("tunnel", "redirect") and res.get("url"):
                        print(f"[YT] Успешно через Cobalt: {base_url}", flush=True)
                        return res["url"]
                    if status == "picker" and res.get("picker"):
                        first = res["picker"][0].get("url")
                        if first:
                            return first
                print(f"[YT WARN] Cobalt {base_url} status={resp.status}", flush=True)
        except Exception as e:
            print(f"[YT WARN] Cobalt {base_url}: {type(e).__name__}: {e}", flush=True)

    # 2) Резервный API по ключу (если задан YT_API_KEY в переменных окружения)
    if YT_API_KEY:
        try:
            async with session.post(
                API_SOCIALKIT_YT,
                json={"url": url, "access_key": YT_API_KEY, "format": "mp4", "quality": "720p"},
                headers=cobalt_headers,
                timeout=api_timeout,
            ) as resp:
                if resp.status == 200:
                    res = await resp.json(content_type=None)
                    data = res.get("data") or res
                    video_url = data.get("download_url") or data.get("url")
                    if video_url:
                        return video_url
        except Exception as e:
            print(f"[YT WARN] Reserve API: {type(e).__name__}: {e}", flush=True)

    raise ValueError("Ни один внешний API не смог обработать ссылку YouTube")


# ==================== УНИВЕРСАЛЬНАЯ ОТПРАВКА ВИДЕО ====================

async def send_video_from_url(
    session: aiohttp.ClientSession,
    message: Message,
    status_msg: Message,
    video_url: str,
    filename: str,
):
    await status_msg.edit_text("Почти готово, отправляю...")
    # Сначала пробуем прямую отправку по URL (быстро, без нагрузки на сервер)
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
            f"[SEND] Прямая ссылка не сработала за 10с ({type(e).__name__}), скачиваю на сервер...",
            flush=True,
        )
    # Если Telegram не принял ссылку напрямую — скачиваем на сервер и отправляем файлом
    dl_timeout = aiohttp.ClientTimeout(total=90, sock_connect=10, sock_read=20)
    async with session.get(video_url, timeout=dl_timeout) as r:
        r.raise_for_status()
        cl = r.headers.get("Content-Length")
        if cl and int(cl) > MAX_TELEGRAM_SIZE:
            await status_msg.edit_text(
                f"Видео весит {int(cl) / (1024 * 1024):.1f} МБ — больше лимита Telegram (50 МБ). "
                f"Попробуй другой ролик."
            )
            return
        chunks = []
        total = 0
        async for chunk in r.content.iter_chunked(65536):
            total += len(chunk)
            if total > MAX_TELEGRAM_SIZE:
                await status_msg.edit_text("Видео больше 50 МБ (лимит Telegram).")
                return
            chunks.append(chunk)
        video_bytes = b"".join(chunks)
        size_mb = len(video_bytes) / (1024 * 1024)
        print(f"[SEND] video_bytes={size_mb:.1f} MB", flush=True)
        await status_msg.edit_text(f"Отправляю файл ({size_mb:.1f} МБ)...")
        video_file = BufferedInputFile(video_bytes, filename=filename)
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
        "Отправь ссылку на видео или фото из TikTok либо на видео / Shorts из YouTube — "
        "и через пару секунд оно будет у тебя.\n\n"
        "⚠️ Важно: видео тяжелее 50 МБ загрузить не получится (лимит Telegram)."
    )


@dp.message(F.text == "/stats")
async def cmd_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    data = load_stats()
    users = data["users"]
    total_users = len(users)
    started_users = sum(1 for u in users.values() if u.get("started"))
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
                    text=f"@{users[uid]['username']} ({uid})",
                    callback_data=f"view_{uid}",
                )
            ]
            for uid in user_ids
        ]
    )
    await message.answer(text, reply_markup=kb)


@dp.callback_query(F.data.startswith("view_"))
async def view_user(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return
    uid = call.data.split("_")[1]
    data = load_stats()
    user = data["users"].get(uid)
    if not user:
        await call.answer("Пользователь не найден", show_alert=True)
        return
    msgs = user["messages"][-20:]
    text = f"👤 @{user['username']} (ID: {uid})\n"
    text += f"Нажимал /start: {'Да' if user['started'] else 'Нет'}\n\n"
    text += "Последние сообщения:\n"
    for m in msgs:
        text += f"• {m['text']}\n"
    await call.message.edit_text(text[:4000])
    await call.answer()


@dp.message(F.text.regexp(r"https?://(www.|vm.|vt.)?tiktok.com\S+"))
async def handle_tiktok(message: Message):
    match = re.search(r"https?://\S+", message.text)
    url = match.group(0).strip()
    status_msg = await message.reply("Загружаю...")
    connector = aiohttp.TCPConnector(ssl=False)
    try:
        async with aiohttp.ClientSession(headers=HEADERS, connector=connector) as session:
            info = await fetch_tiktok_media(session, url)
            images = info.get("images")
            if images:
                await status_msg.edit_text("Ещё чуть-чуть...")
                photos = images[:10]
                img_timeout = aiohttp.ClientTimeout(total=30, sock_connect=8, sock_read=15)
                for i, img_url in enumerate(photos):
                    async with session.get(img_url, timeout=img_timeout) as r:
                        r.raise_for_status()
                        img_bytes = await r.read()
                        photo_file = BufferedInputFile(img_bytes, filename=f"tiktok_{i}.jpg")
                        caption = CAPTION if i == len(photos) - 1 else None
                        await bot.send_photo(
                            chat_id=message.chat.id, photo=photo_file, caption=caption
                        )
                await status_msg.delete()
                return
            video_url = info.get("video")
            if not video_url:
                raise ValueError("Пустая ссылка на видео")
            await send_video_from_url(session, message, status_msg, video_url, "tiktok_video.mp4")
    except Exception as e:
        print(f"[TT ERROR] {type(e).__name__}: {e}", flush=True)
        reason = str(e).lower()
        if isinstance(e, asyncio.TimeoutError) or "timeout" in reason or "timed out" in reason:
            msg = (
                "Слишком долгая загрузка (таймаут). Видео тяжёлое или TikTok тормозит — "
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


@dp.message(F.text.regexp(r"https?://(www.|m.)?(youtube.com/(watch?v=|shorts/)|youtu.be/)\S+"))
async def handle_youtube(message: Message):
    match = re.search(r"https?://\S+", message.text)
    url = match.group(0).strip()
    status_msg = await message.reply("Загружаю с YouTube...")
    connector = aiohttp.TCPConnector(ssl=False)
    try:
        async with aiohttp.ClientSession(headers=HEADERS, connector=connector) as session:
            video_url = await fetch_youtube_media(session, url)
            await send_video_from_url(session, message, status_msg, video_url, "youtube_video.mp4")
    except Exception as e:
        print(f"[YT ERROR] {type(e).__name__}: {e}", flush=True)
        reason = str(e).lower()
        if isinstance(e, asyncio.TimeoutError) or "timeout" in reason or "timed out" in reason:
            msg = "Слишком долгая загрузка (таймаут). Попробуй ещё раз через минуту."
        elif "too big" in reason or "file is too big" in reason:
            msg = "Видео слишком большое для Telegram (лимит 50 МБ)."
        else:
            msg = "Не удалось загрузить видео с YouTube через внешние серверы. Попробуй позже."
        try:
            await status_msg.edit_text(msg)
        except Exception:
            await message.answer(msg)


async def main():
    print("Bot (TikTok + YouTube API, aiogram 3) is running...", flush=True)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped.")
