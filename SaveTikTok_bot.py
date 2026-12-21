import asyncio
import re
import aiohttp
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import BufferedInputFile, Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
import os
import json
import time

TOKEN = os.getenv("BOT_TOKEN")  # Токен Telegram-бота
CAPTION = "Рад был помочь, @SaveAsTT_bot"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

# Собираем полные адреса API без искажения путей
API_TIKWM = "https://" + ".".join(["www", "tikwm", "com"]) + "/api/"
API_LOVETIK = "https://" + ".".join(["lovetik", "com"]) + "/api/ajax/search"

bot = Bot(token=TOKEN)
dp = Dispatcher()

ADMIN_ID = 5271199341
STATS_FILE = "stats.json"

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
        data["users"][uid] = {"username": username or "NoUsername", "started": False, "messages": []}
    data["users"][uid]["messages"].append({"text": text, "time": int(time.time())})
    # храним только последние 50 сообщений на пользователя
    data["users"][uid]["messages"] = data["users"][uid]["messages"][-50:]
    data["total_messages"] += 1
    save_stats(data)

def record_start(user_id, username):
    data = load_stats()
    uid = str(user_id)
    if uid not in data["users"]:
        data["users"][uid] = {"username": username or "NoUsername", "started": False, "messages": []}
    data["users"][uid]["started"] = True
    save_stats(data)


class LoggingMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data: dict):
        username = event.from_user.username or "NoUsername"
        text = event.text or f"[{event.content_type}]"
        print(f"[LOG] @{username} ({event.from_user.id}): {text}", flush=True)
        
        # Запись статистики
        if event.text and event.text.startswith("/start"):
            record_start(event.from_user.id, event.from_user.username)
        else:
            record_message(event.from_user.id, event.from_user.username, text)
        
        return await handler(event, data)


dp.message.middleware(LoggingMiddleware())


async def fetch_tiktok_media(session: aiohttp.ClientSession, url: str) -> dict:
    """Асинхронно получает ссылки на видео (без водяного знака) или фото через TikWM и резервный LoveTik."""
    # 1. Основной источник: TikWM API
    try:
        async with session.post(
            API_TIKWM,
            data={"url": url, "hd": 1},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 200:
                res = await resp.json(content_type=None)
                if res.get("code") == 0 and res.get("data"):
                    d = res["data"]
                    video = d.get("hdplay") or d.get("play")
                    if video and video.startswith("/"):
                        video = "https://" + ".".join(["www", "tikwm", "com"]) + video
                    return {"images": d.get("images"), "video": video}
    except Exception as e:
        print(f"[WARN] TikWM: {type(e).__name__}: {e}")

    # 2. Резервный источник: LoveTik API
    async with session.post(
        API_LOVETIK,
        data={"query": url},
        timeout=aiohttp.ClientTimeout(total=15),
    ) as resp:
        resp.raise_for_status()
        res = await resp.json(content_type=None)
        links = res.get("links") or []
        video = next((x["a"] for x in links if x.get("t") == "MP4" and x.get("a")), None)
        if not video and links:
            video = links[0].get("a")
        if not video:
            raise ValueError("Не удалось получить ссылку на медиа ни от одного API")
        return {"images": None, "video": video}


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer("Привет! \n\nОтправь ссылку на видео или фото из TikTok, и через пару секунд оно будет у тебя без водяного знака.")


@dp.message(F.text == "/stats")
async def cmd_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return  # игнорируем не-админа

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
    
    # Кнопки: по 10 на страницу
    user_ids = list(users.keys())[:10]  # можно добавить пагинацию позже
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"@{users[uid]['username']} ({uid})", callback_data=f"view_{uid}")]
        for uid in user_ids
    ])
    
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
    
    await call.message.edit_text(text[:4000])  # лимит Телеграма
    await call.answer()


@dp.message(F.text.regexp(r"https?://(www\.|vm\.|vt\.)?tiktok\.com/\S+"))
async def handle_tiktok(message: Message):
    # Вырезаем чистую ссылку из текста, даже если пользователь прислал её с описанием
    match = re.search(r"https?://\S+", message.text)
    url = match.group(0).strip()
    status_msg = await message.reply("Загружаю...")

    connector = aiohttp.TCPConnector(ssl=False)
    try:
        async with aiohttp.ClientSession(headers=HEADERS, connector=connector) as session:
            info = await fetch_tiktok_media(session, url)

            # Если это слайд-шоу из фото
            images = info.get("images")
            if images:
                await status_msg.edit_text("Ещё чуть-чуть...")
                photos = images[:10]
                for i, img_url in enumerate(photos):
                    async with session.get(img_url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                        r.raise_for_status()
                        img_bytes = await r.read()
                    photo_file = BufferedInputFile(img_bytes, filename=f"tiktok_{i}.jpg")
                    caption = CAPTION if i == len(photos) - 1 else None
                    await bot.send_photo(chat_id=message.chat.id, photo=photo_file, caption=caption)
                await status_msg.delete()
                return

            # Если это видео
            video_url = info.get("video")
            if not video_url:
                raise ValueError("Пустая ссылка на видео")

            await status_msg.edit_text("Почти готово, отправляю...")

            # 1. Пробуем отдать прямую ссылку серверам Telegram (0 нагрузки на твой ПК/RAM)
            try:
                await bot.send_video(
                    chat_id=message.chat.id,
                    video=video_url,
                    caption=CAPTION,
                    request_timeout=40,
                )
                await status_msg.delete()
                return
            except Exception:
                pass

            # 2. Запасной вариант: скачиваем в оперативную память (RAM) и отправляем файлом
            async with session.get(video_url, timeout=aiohttp.ClientTimeout(total=40)) as r:
                r.raise_for_status()
                video_bytes = await r.read()

            if len(video_bytes) > 50 * 1024 * 1024:
                await status_msg.edit_text("Видео больше 50 МБ (лимит Telegram).")
                return

            video_file = BufferedInputFile(video_bytes, filename="tiktok_video.mp4")
            await bot.send_video(
                chat_id=message.chat.id,
                video=video_file,
                caption=CAPTION,
                request_timeout=120,
            )
            await status_msg.delete()

    except Exception as e:
        print(f"[TT ERROR] {type(e).__name__}: {e}")
        await status_msg.edit_text(
            "Не удалось загрузить видео. Проверь ссылку или попробуй через минуту."
        )


async def main():
    print("TikTok bot (aiogram 3) is running...")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("TikTok bot stopped.")
