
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

# ==================== НАСТРОЙКИ ====================

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN!")

CAPTION = "Рад был помочь, @SaveAsTT_bot"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

API_TIKWM = "https://www.tikwm.com/api/"
API_LOVETIK = "https://lovetik.com/api/ajax/search"

ADMIN_ID = 5271199341
STATS_FILE = "stats.json"

MAX_TELEGRAM_SIZE = 50 * 1024 * 1024
FAST_HD_LIMIT = 20 * 1024 * 1024

bot = Bot(token=TOKEN)
dp = Dispatcher()

stats_lock = threading.Lock()

# ==================== СТАТИСТИКА ====================

def load_stats():
    if not os.path.exists(STATS_FILE):
        return {
            "users": {},
            "total_messages": 0
        }

    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        data.setdefault("users", {})
        data.setdefault("total_messages", 0)

        return data

    except Exception as e:
        print(f"[STATS ERROR] {e}", flush=True)

        return {
            "users": {},
            "total_messages": 0
        }

def save_stats(data):
    temp_file = STATS_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )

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

        user["username"] = (
            username
            or user.get("username", "NoUsername")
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
            "<code>/post Привет! Бот работает в штатном режиме.</code>",
            parse_mode="HTML",
        )
        return

    data = load_stats()

    user_ids = list(data.get("users", {}).keys())

    if not user_ids:
        await message.answer(
            "В базе пока нет пользователей для рассылки."
        )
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

    record_start(
        int(raw),
        "AddedManually"
    )

    await message.answer(
        f"✅ Пользователь <code>{raw}</code> добавлен в базу.",
        parse_mode="HTML",
    )

@dp.message(Command("export"))
async def cmd_export(message: Message):

    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    if not os.path.exists(STATS_FILE):
        await message.answer(
            "Файл stats.json ещё не создан."
        )
        return

    await message.answer_document(
        FSInputFile(
            STATS_FILE,
            filename="stats.json"
        ),
        caption="Резервная копия базы пользователей.",
    )

@dp.message(F.document)
async def handle_admin_files(message: Message):

    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    file_name = message.document.file_name or ""

    if file_name != "stats.json":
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
            raise ValueError(
                "Некорректная база пользователей"
            )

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

    api_timeout = aiohttp.ClientTimeout(
        total=15,
        sock_connect=8,
        sock_read=10
    )

    # 1. Пробуем TikWM

    try:
        async with session.get(
            API_TIKWM,
            params={
                "url": url,
                "hd": 1
            },
            timeout=api_timeout,
        ) as resp:

            if resp.status == 200:

                try:
                    res = await resp.json(
                        content_type=None
                    )
                except Exception:
                    res = {}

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
                        video = (
                            d.get("play")
                            or d.get("hdplay")
                        )

                    if video and video.startswith("/"):
                        video = (
                            "https://www.tikwm.com" + video
                        )

                    if video or d.get("images"):
                        return {
                            "images": d.get("images"),
                            "video": video
                        }

            else:
                print(
                    f"[WARN] TikWM status={resp.status}",
                    flush=True
                )

    except Exception as e:
        print(
            f"[WARN] TikWM: {type(e).__name__}: {e}",
            flush=True
        )

    # 2. Если TikWM не сработал — пробуем LoveTik

    try:
        headers_lovetik = {
            **HEADERS,
            "Origin": "https://lovetik.com",
            "Referer": "https://lovetik.com/",
            "X-Requested-With": "XMLHttpRequest",
        }

        async with session.post(
            API_LOVETIK,
            data={"query": url},
            headers=headers_lovetik,
            timeout=api_timeout,
        ) as resp:

            body = await resp.text()

            if resp.status == 200:

                try:
                    res = json.loads(body)
                except Exception:
                    res = {}

                links = res.get("links") or []

                video = next(
                    (
                        x["a"]
                        for x in links
                        if x.get("t") == "MP4"
                        and x.get("a")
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
                f"[WARN] LoveTik status={resp.status} "
                f"body={body[:120]}",
                flush=True
            )

    except Exception as e:
        print(
            f"[WARN] LoveTik: {type(e).__name__}: {e}",
            flush=True
        )

    raise ValueError(
        "Не удалось получить ссылку на медиа ни от одного API"
    )

# ==================== СТАРТ ====================

@dp.message(CommandStart())
async def cmd_start(message: Message):

    await message.answer(
        "Привет!\n\n"
        "Отправь ссылку на видео или фото из TikTok, "
        "и через пару секунд оно будет у тебя без водяного знака."
    )

# ==================== СТАТИСТИКА ====================

@dp.message(Command("stats"))
async def cmd_stats(message: Message):

    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    data = load_stats()

    users = data["users"]

    total_users = len(users)

    started_users = sum(
        1
        for u in users.values()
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

    match = re.search(
        r"https?://\S+",
        message.text
    )

    if not match:
        return

    url = match.group(0).strip()

    status_msg = await message.reply(
        "Загружаю..."
    )

    connector = aiohttp.TCPConnector(ssl=False)

    try:
        async with aiohttp.ClientSession(
            headers=HEADERS,
            connector=connector
        ) as session:

            info = await fetch_tiktok_media(
                session,
                url
            )

            images = info.get("images")

            # Если TikTok вернул фотографии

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
                        caption=caption
                    )

                await status_msg.delete()

                return

            # Если TikTok вернул видео

            video_url = info.get("video")

            if not video_url:
                raise ValueError(
                    "Пустая ссылка на видео"
                )

            print(
                f"[TT] Получена ссылка на видео",
                flush=True
            )

            await status_msg.edit_text(
                "Почти готово, отправляю..."
            )

            # Сначала пробуем отправить видео по ссылке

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
                    f"[TT] Прямая ссылка не сработала "
                    f"({type(e).__name__}), скачиваю на сервер...",
                    flush=True
                )

            # Если прямая отправка не сработала — скачиваем файл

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

                cl = r.headers.get("Content-Length")

                if cl and int(cl) > MAX_TELEGRAM_SIZE:

                    await status_msg.edit_text(
                        f"Видео весит "
                        f"{int(cl) / (1024 * 1024):.1f} МБ — "
                        f"больше лимита Telegram (50 МБ). "
                        f"Попробуй другой ролик."
                    )

                    return

                chunks = []
                total = 0

                async for chunk in r.content.iter_chunked(65536):

                    total += len(chunk)

                    if total > MAX_TELEGRAM_SIZE:

                        await status_msg.edit_text(
                            "Видео больше 50 МБ "
                            "(лимит Telegram)."
                        )

                        return

                    chunks.append(chunk)

            video_bytes = b"".join(chunks)

            size_mb = len(video_bytes) / (1024 * 1024)

            print(
                f"[TT] video_bytes={size_mb:.1f} MB",
                flush=True
            )

            await status_msg.edit_text(
                f"Отправляю файл ({size_mb:.1f} МБ)..."
            )

            video_file = BufferedInputFile(
                video_bytes,
                filename="tiktok_video.mp4"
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

        elif (
            "too big" in reason
            or "file is too big" in reason
            or "50 мб" in reason
        ):

            msg = (
                "Видео слишком большое для Telegram "
                "(лимит 50 МБ)."
            )

        elif (
            "403" in reason
            or "forbidden" in reason
        ):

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

# ==================== ЗАПУСК БОТА ====================

async def main():

    print(
        "TikTok bot (aiogram 3) is running...",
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
        print(
            "TikTok bot stopped.",
            flush=True
        )
