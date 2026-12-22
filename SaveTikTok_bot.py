import asyncio
import json
import os
import re
import time

import aiohttp
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

TOKEN = os.getenv("BOT_TOKEN")
CAPTION = "Рад был помочь, @SaveAsTT_bot"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

API_TIKWM = "https://tikwm.com"
API_LOVETIK = "https://lovetik.com"
API_TIKLYDOWN = "https://api.tiklydown.eu.org/api/download"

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
            return json.load(f)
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


async def fetch_tiktok_media(session: aiohttp.ClientSession, url: str) -> dict:
    api_timeout = aiohttp.ClientTimeout(total=15, sock_connect=8, sock_read=10)

    # 1) LoveTik
    try:
        async with session.post(
            API_LOVETIK,
            data={"query": url},
            timeout=api_timeout,
        ) as resp:
            body = await resp.text()
            print(f"[LOVETIK] status={resp.status} body={body[:150]}", flush=True)
            if resp.status == 200:
                try:
                    res = json.loads(body)
                except json.JSONDecodeError:
                    res = {}
                links = res.get("links") or []
                video = next((x["a"] for x in links if x.get("t") == "MP4" and x.get("a")), None)
                if not video and links:
                    video = links[0].get("a")
                if video:
                    return {"images": None, "video": video}
    except Exception as e:
        print(f"[WARN] LoveTik: {type(e).__name__}: {e}", flush=True)

    # 2) TikWM
    try:
        async with session.post(
            API_TIKWM,
            data={"url": url, "hd": 1},
            timeout=api_timeout,
        ) as resp:
            body = await resp.text()
            print(f"[TIKWM] status={resp.status} body={body[:150]}", flush=True)
            if resp.status == 200:
                try:
                    res = json.loads(body)
                except json.JSONDecodeError:
                    res = {}
                if res.get("code") == 0 and res.get("data"):
                    d = res["data"]
                    hd_size = d.get("hd_size") or 0
                    if d.get("hdplay") and (hd_size == 0 or hd_size <= FAST_HD_LIMIT):
                        video = d.get("hdplay")
                    else:
                        video = d.get("play") or d.get("hdplay")
                    if video and video.startswith("/"):
                        video = "https://tikwm.com" + video
                    if video:
                        return {"images": d.get("images"), "video": video}
    except Exception as e:
        print(f"[WARN] TikWM: {type(e).__name__}: {e}", flush=True)

    # 3) TiklyDown
    try:
        async with session.get(
            API_TIKLYDOWN,
            params={"url": url},
            timeout=api_timeout,
        ) as resp:
            body = await resp.text()
            print(f"[TIKLY] status={resp.status} body={body[:150]}", flush=True)
            if resp.status == 200:
                try:
                    res = json.loads(body)
                except json.JSONDecodeError:
                    res = {}
                video = (res.get("video") or {}).get("noWatermark")
                images = res.get("images")
                if video or images:
                    return {"images": images, "video": video}
    except Exception as e:
        print(f"[WARN] TiklyDown: {type(e).__name__}: {e}", flush=True)

    raise ValueError("Все API временно недоступны. Попробуй позже.")


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(
        "Привет!\n\nОтправь ссылку на видео или фото из TikTok, "
        "и через пару секунд оно будет у тебя без водяного знака."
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


@dp.message(F.text.regexp(r"https?://(www\.|vm\.|vt\.)?tiktok\.com/\S+"))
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

            print(f"[TT] video_url={video_url[:120]}...", flush=True)
            await status_msg.edit_text("Почти готово, отправляю...")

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
                    f"[TT] Прямая ссылка не сработала за 10с ({type(e).__name__}), скачиваю на сервер...",
                    flush=True,
                )

            dl_timeout = aiohttp.ClientTimeout(total=40, sock_connect=10, sock_read=15)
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
            print(f"[TT] video_bytes={size_mb:.1f} MB", flush=True)

            await status_msg.edit_text(f"Отправляю файл ({size_mb:.1f} МБ)...")
            video_file = BufferedInputFile(video_bytes, filename="tiktok_video.mp4")
            await bot.send_video(
                chat_id=message.chat.id,
                video=video_file,
                caption=CAPTION,
                request_timeout=120,
            )
            await status_msg.delete()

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


async def main():
    print("TikTok bot (aiogram 3) is running...", flush=True)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("TikTok bot stopped.")
