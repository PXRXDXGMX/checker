import asyncio
import logging
import os
import warnings
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.types import Update, FSInputFile
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
OWNER = int(os.getenv("OWNER_ID"))

LOGS = Path("logs")
LOGS.mkdir(exist_ok=True)

CLEAR_LIMIT = 1000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
warnings.filterwarnings("ignore", message=".*Telegram Bot API was updated.*")

dp = Dispatcher()
bot: Bot = None

# key = (chat_id, msg_id)
msg_cache: dict[tuple[int, int], dict] = {}
chat_logs: dict[int, list[str]] = {}
my_msgs: set[tuple[int, int]] = set()


def append_log(chat_id: int, line: str):
    chat_logs.setdefault(chat_id, []).append(line)


def parse_msg(bm: dict) -> dict:
    sender = bm.get("from") or {}
    chat = bm.get("chat") or {}

    uid = sender.get("id") or chat.get("id")
    uname = sender.get("username") or chat.get("username")
    display = (
        uname
        or sender.get("first_name")
        or chat.get("first_name")
        or chat.get("title")
        or f"id:{uid or 'unknown'}"
    )

    if not uname and uid:
        display = f"{display} (tg_id:{uid})"

    result = {
        "user": display,
        "user_id": uid,
        "text": bm.get("text"),
        "caption": bm.get("caption"),
        "media_type": None,
        "file_id": None,
        "date": bm.get("date"),
    }

    for kind in ("photo", "video", "document", "audio", "voice", "sticker", "animation", "video_note"):
        if bm.get(kind):
            result["media_type"] = kind
            if kind == "photo":
                photos = bm["photo"]
                result["file_id"] = photos[-1]["file_id"] if photos else None
            else:
                result["file_id"] = bm[kind].get("file_id") if bm[kind] else None
            break

    return result


async def forward_media(data: dict):
    mt = data.get("media_type")
    fid = data.get("file_id")
    if not mt or not fid:
        return
    cap = data.get("caption")
    try:
        if mt == "photo":
            await bot.send_photo(OWNER, fid, caption=cap)
        elif mt == "video":
            await bot.send_video(OWNER, fid, caption=cap)
        elif mt == "document":
            await bot.send_document(OWNER, fid, caption=cap)
        elif mt == "audio":
            await bot.send_audio(OWNER, fid, caption=cap)
        elif mt == "voice":
            await bot.send_voice(OWNER, fid)
        elif mt == "sticker":
            await bot.send_sticker(OWNER, fid)
        elif mt == "animation":
            await bot.send_animation(OWNER, fid, caption=cap)
        elif mt == "video_note":
            await bot.send_video_note(OWNER, fid)
    except Exception:
        pass


async def flush_chat_log(chat_id: int):
    lines = chat_logs.get(chat_id)
    if not lines:
        return
    path = LOGS / f"chat_{chat_id}.txt"
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    await bot.send_document(OWNER, FSInputFile(path), caption=f"chat log {chat_id}")
    chat_logs.pop(chat_id, None)


@dp.update.outer_middleware()
async def main_middleware(handler, update: Update, data: dict):
    await process(update)


async def process(update: Update):
    raw = update.model_dump()

    # новое сообщение
    bm = raw.get("business_message")
    if bm:
        chat_id = bm["chat"]["id"]
        msg_id = bm["message_id"]
        from_id = (bm.get("from") or {}).get("id")

        if from_id == OWNER:
            my_msgs.add((chat_id, msg_id))
        else:
            data = parse_msg(bm)
            msg_cache[(chat_id, msg_id)] = data
            preview = data["text"] or data["caption"] or f"[{data['media_type'] or 'медиа'}]"
            ts = datetime.fromtimestamp(data["date"]).strftime("%Y-%m-%d %H:%M:%S")
            append_log(chat_id, f"[{ts}] @{data['user']}: {preview}")

    # редактирование
    ebm = raw.get("edited_business_message")
    if ebm:
        from_id = ebm.get("from", {}).get("id")
        if from_id == OWNER:
            return

        chat_id = ebm["chat"]["id"]
        msg_id = ebm["message_id"]
        new = parse_msg(ebm)
        old = msg_cache.get((chat_id, msg_id))
        msg_cache[(chat_id, msg_id)] = new

        await bot.send_message(
            OWNER,
            f"[edit]\n"
            f"от: @{new['user']}\n"
            f"было: {old['text'] if old else '[неизвестно]'}\n"
            f"стало: {new['text'] or new['caption']}"
        )
        if old:
            await forward_media(old)

    # удаление
    dbm = raw.get("deleted_business_messages")
    if dbm:
        chat_id = dbm["chat"]["id"]
        ids = dbm.get("message_ids", [])

        if len(ids) >= CLEAR_LIMIT:
            await bot.send_message(OWNER, f"чат {chat_id} очищен отправляю историю")
            await flush_chat_log(chat_id)
            return

        for mid in ids:
            if (chat_id, mid) in my_msgs:
                my_msgs.discard((chat_id, mid))
                continue

            data = msg_cache.pop((chat_id, mid), None)
            if not data:
                continue

            await bot.send_message(
                OWNER,
                f"[delete]\n"
                f"от: @{data['user']}\n"
                f"сообщение: {data['text'] or data['caption'] or '[медиа]'}"
            )
            await forward_media(data)


async def main():
    global bot
    bot = Bot(TOKEN)

    me = await bot.get_me()
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    await bot.send_message(OWNER, f"bot started @{me.username} {started_at}")

    await dp.start_polling(bot, allowed_updates=[
        "message",
        "edited_message",
        "business_connection",
        "business_message",
        "edited_business_message",
        "deleted_business_messages",
    ])


if __name__ == "__main__":
    asyncio.run(main())
