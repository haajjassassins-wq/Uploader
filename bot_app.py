import os
import json
import sqlite3
import asyncio
import logging
import time
from typing import Any, List, Tuple, Dict, Optional

from pyrogram import Client, filters, enums, idle
from pyrogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
    Message,
    ForceReply,
)
from pyrogram.errors import (
    UserNotParticipant,
    MessageNotModified,
    FloodWait,
    MessageIdInvalid,
    UserIsBlocked,
    InputUserDeactivated,
    UserDeactivated,
    UserDeactivatedBan,
    PeerIdInvalid,
    Forbidden,
)

# =====================================================
# Logging
# =====================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# =====================================================
# Helpers for env config
# =====================================================
def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Environment variable {name} is required")
    return value

def parse_chat_id(value: str) -> Any:
    value = str(value).strip()
    if value.lstrip("-").isdigit():
        return int(value)
    return value

def parse_msg_id(value: str) -> str:
    value = str(value).strip()
    if not value:
        return ""
    if "/" in value:
        value = value.split("/")[-1]
    return value

# =====================================================
# Main config - set these in Environment Variables
# =====================================================
API_ID = int(os.getenv("API_ID", "123456"))
API_HASH = os.getenv("API_HASH", "your_api_hash")
BOT_TOKEN = os.getenv("BOT_TOKEN", "your_bot_token")
OWNER_ID = int(os.getenv("OWNER_ID", "123456789"))
DB_CHANNEL_ID = parse_chat_id(os.getenv("DB_CHANNEL_ID", "-1001234567890"))
INITIAL_SETTINGS_MSG_ID = parse_msg_id(os.getenv("SETTINGS_MSG_ID", ""))
INITIAL_DB_MSG_ID = parse_msg_id(os.getenv("DB_MSG_ID", ""))

app = Client(
    "UltraPremiumBot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    parse_mode=enums.ParseMode.MARKDOWN,
)

BOT_USERNAME = ""

# =====================================================
# Storage tags
# =====================================================
SETTINGS_TAG = "#ULTRABOT_CFG"
DB_TAG = "#ULTRABOT_DB"
GROUP_TAG = "📦 ULTRA_PREMIUM_GROUP_DATA_V2"

# =====================================================
# Globals
# =====================================================
STATE_FILE = "bot_state.json"
settings_msg_id: Optional[int] = None
db_msg_id: Optional[int] = None
bot_settings: Dict[str, str] = {}

def load_state() -> Dict[str, Any]:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    data = {}
    if INITIAL_SETTINGS_MSG_ID.isdigit():
        data["settings_msg_id"] = int(INITIAL_SETTINGS_MSG_ID)
    if INITIAL_DB_MSG_ID.isdigit():
        data["db_msg_id"] = int(INITIAL_DB_MSG_ID)
    return data

def save_state() -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {"settings_msg_id": settings_msg_id, "db_msg_id": db_msg_id},
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception as e:
        logger.warning("save state error: %s", e)

DEFAULT_SETTINGS = {
    "text_start": "🌟 *به ربات آپلودر پریمیوم خوش آمدید!*",
    "text_force_sub": "⛔ *دسترسی محدود!*\n\nابتدا در کانال‌های زیر عضو شوید:",
    "text_password": "🔐 *این فایل رمزدار است!*\n\nرمز عبور را وارد کنید:",
    "text_wrong_pass": "❌ *رمز اشتباه است!*\n\nدوباره تلاش کنید:",
    "text_file_sent": "✅ *فایل با موفقیت ارسال شد!*",
    "text_after_file": "⚠️ فایل را ذخیره کنید!",
    "text_banned": "🚫 *شما مسدود شده‌اید!*",
    "text_creator": "👨‍💻 *سازنده ربات*",
    "spoiler": "off",
    "global_password": "",
    "auto_delete": "0",
    "force_sub": "",
    "admins": str(OWNER_ID),
    "task_active": "off",
    "task_text": "👇 برای دریافت فایل دکمه را بزنید:",
    "task_button_text": "📥 دریافت فایل",
    "maintenance": "off",
    "maintenance_text": "🔧 *ربات در حال تعمیر است!*",
    "max_retries_pass": "5",
    "protect_content": "off",
    "caption_all_files": "on",
}

# =====================================================
# RAM SQLite DB
# =====================================================
conn = sqlite3.connect(":memory:", check_same_thread=False)
cursor = conn.cursor()
cursor.executescript(
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id   INTEGER PRIMARY KEY,
        username  TEXT,
        full_name TEXT,
        joined_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS file_logs (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        file_code TEXT,
        user_id   INTEGER,
        sent_at   TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS file_views (
        file_code TEXT PRIMARY KEY,
        views     INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS banned_users (
        user_id INTEGER PRIMARY KEY,
        reason  TEXT
    );
    """
)
conn.commit()

# State storage
admin_states: Dict[int, Dict[str, Any]] = {}
pass_attempts: Dict[int, int] = {}

# =====================================================
# Channel message search
# =====================================================
async def find_msg_by_tag(client: Client, tag: str) -> Optional[Message]:
    global settings_msg_id, db_msg_id
    state = load_state()
    mid = state.get("settings_msg_id") if tag == SETTINGS_TAG else state.get("db_msg_id")
    if not mid:
        return None
    try:
        msg = await client.get_messages(DB_CHANNEL_ID, int(mid))
        text = msg.text or msg.caption or ""
        if msg and not getattr(msg, "empty", False) and tag in text:
            return msg
    except Exception as e:
        logger.warning("get saved msg_id for %s error: %s", tag, e)
    return None

# =====================================================
# Settings load/save
# =====================================================
async def load_settings(client: Client) -> None:
    global bot_settings, settings_msg_id
    bot_settings = DEFAULT_SETTINGS.copy()
    logger.info("🔍 Searching settings in DB channel...")
    msg = await find_msg_by_tag(client, SETTINGS_TAG)
    if msg:
        try:
            raw = msg.text or msg.caption or ""
            json_start = raw.find("{")
            if json_start != -1:
                loaded = json.loads(raw[json_start:])
                if isinstance(loaded, dict):
                    bot_settings.update({str(k): str(v) for k, v in loaded.items()})
                    settings_msg_id = msg.id
                    logger.info("✅ Settings loaded msg_id=%s", settings_msg_id)
                    return
        except Exception as e:
            logger.warning("parse settings error: %s", e)
    logger.info("⚠️ Settings not found. Saving defaults...")
    await save_settings(client)

async def save_settings(client: Client) -> None:
    global settings_msg_id
    text = f"{SETTINGS_TAG}\n{json.dumps(bot_settings, ensure_ascii=False)}"
    if settings_msg_id:
        try:
            await client.edit_message_text(DB_CHANNEL_ID, settings_msg_id, text)
            save_state()
            logger.info("✅ Settings updated msg_id=%s", settings_msg_id)
            return
        except MessageNotModified:
            return
        except MessageIdInvalid:
            settings_msg_id = None
        except Exception as e:
            logger.warning("edit settings error: %s", e)
            settings_msg_id = None
    try:
        msg = await client.send_message(DB_CHANNEL_ID, text)
        settings_msg_id = msg.id
        save_state()
        logger.info("✅ New settings saved msg_id=%s", settings_msg_id)
    except Exception as e:
        logger.error("save_settings error: %s", e)

# =====================================================
# DB load/save
# =====================================================
def db_to_json() -> str:
    data = {"users": [], "banned_users": [], "file_views": []}
    try:
        cursor.execute("SELECT user_id, username, full_name, joined_at FROM users")
        data["users"] = [
            {"user_id": r[0], "username": r[1], "full_name": r[2], "joined_at": r[3]}
            for r in cursor.fetchall()
        ]
        cursor.execute("SELECT user_id, reason FROM banned_users")
        data["banned_users"] = [
            {"user_id": r[0], "reason": r[1]} for r in cursor.fetchall()
        ]
        cursor.execute("SELECT file_code, views FROM file_views")
        data["file_views"] = [
            {"file_code": r[0], "views": r[1]} for r in cursor.fetchall()
        ]
    except Exception as e:
        logger.error("db_to_json error: %s", e)
    return json.dumps(data, ensure_ascii=False)

def json_to_db(json_str: str) -> None:
    try:
        data = json.loads(json_str)
        if not isinstance(data, dict):
            return
        for u in data.get("users", []):
            cursor.execute(
                "INSERT OR IGNORE INTO users (user_id, username, full_name, joined_at) VALUES (?, ?, ?, ?)",
                (u.get("user_id"), u.get("username"), u.get("full_name"), u.get("joined_at")),
            )
        for b in data.get("banned_users", []):
            cursor.execute(
                "INSERT OR IGNORE INTO banned_users (user_id, reason) VALUES (?, ?)",
                (b.get("user_id"), b.get("reason")),
            )
        for f in data.get("file_logs", []):
            try:
                cursor.execute(
                    "INSERT INTO file_logs (file_code, user_id, sent_at) VALUES (?, ?, ?)",
                    (f.get("file_code"), f.get("user_id"), f.get("sent_at")),
                )
            except Exception:
                pass
        for v in data.get("file_views", []):
            try:
                cursor.execute(
                    "INSERT OR REPLACE INTO file_views (file_code, views) VALUES (?, ?)",
                    (str(v.get("file_code")), int(v.get("views", 0))),
                )
            except Exception:
                pass
        conn.commit()
        logger.info("✅ DB restored from channel.")
    except Exception as e:
        logger.error("json_to_db error: %s", e)

def extract_json_object(text: str) -> str:
    clean = (text or "").replace("`", "").strip()
    decoder = json.JSONDecoder()
    for i, ch in enumerate(clean):
        if ch != "{":
            continue
        try:
            obj, end = decoder.raw_decode(clean[i:])
            return clean[i:i + end]
        except Exception:
            continue
    return ""

async def load_db(client: Client) -> None:
    global db_msg_id
    logger.info("🔍 Loading DB backup from saved msg_id...")
    msg = await find_msg_by_tag(client, DB_TAG)
    if msg:
        try:
            raw = ""
            if msg.document:
                path = await client.download_media(msg, file_name="ultrabot_db_loaded.json")
                if path:
                    with open(path, "r", encoding="utf-8") as f:
                        raw = f.read()
                    try:
                        os.remove(path)
                    except Exception:
                        pass
            else:
                raw = msg.text or msg.caption or ""
            json_part = extract_json_object(raw)
            if json_part:
                json_to_db(json_part)
                db_msg_id = msg.id
                logger.info("✅ DB loaded msg_id=%s", db_msg_id)
                return
        except Exception as e:
            logger.warning("load_db error: %s", e)
    logger.info("ℹ️ No previous DB found. Starting empty.")

async def save_db(client: Client) -> None:
    global db_msg_id
    json_str = db_to_json()
    backup_path = "ultrabot_db_backup.json"
    old_msg_id = db_msg_id
    try:
        with open(backup_path, "w", encoding="utf-8") as f:
            f.write(json_str)
        msg = await client.send_document(
            chat_id=DB_CHANNEL_ID,
            document=backup_path,
            caption=f"{DB_TAG}\nDB backup JSON | users/bans/file_views - no file_logs",
        )
        db_msg_id = msg.id
        save_state()
        logger.info("✅ DB document backup saved msg_id=%s size=%s chars", db_msg_id, len(json_str))
        if old_msg_id and old_msg_id != db_msg_id:
            try:
                await client.delete_messages(DB_CHANNEL_ID, old_msg_id)
            except Exception as e:
                logger.warning("delete old DB backup failed: %s", e)
    except Exception as e:
        logger.error("save_db document error: %s", e)
    finally:
        try:
            os.remove(backup_path)
        except Exception:
            pass

async def periodic_db_backup(client: Client) -> None:
    while True:
        await asyncio.sleep(77000)
        try:
            await save_db(client)
        except Exception as e:
            logger.warning("periodic_db_backup error: %s", e)

async def import_db_from_text(client: Client, db_text: str) -> bool:
    try:
        json_part = extract_json_object(db_text)
        if not json_part:
            return False
        json_to_db(json_part)
        await save_db(client)
        return True
    except Exception as e:
        logger.error("import_db_from_text error: %s", e)
        return False

async def import_settings_from_text(client: Client, json_text: str) -> bool:
    global bot_settings
    try:
        clean = json_text.strip()
        for old_tag in [
            "🔒 ULTRA_PREMIUM_BOT_SETTINGS_V3 🔒",
            "🔒 ULTRA_PREMIUM_BOT_SETTINGS_V2 🔒",
            "#ULTRA_BOT_SETTINGS_V4",
            SETTINGS_TAG,
        ]:
            clean = clean.replace(old_tag, "").strip()
        json_start = clean.find("{")
        if json_start == -1:
            return False
        loaded = json.loads(clean[json_start:])
        if not isinstance(loaded, dict):
            return False
        new_settings = DEFAULT_SETTINGS.copy()
        new_settings.update({str(k): str(v) for k, v in loaded.items()})
        bot_settings = new_settings
        await save_settings(client)
        logger.info("✅ Old settings imported.")
        return True
    except Exception as e:
        logger.error("import_settings error: %s", e)
        return False

# =====================================================
# Small helpers
# =====================================================
def S(key: str) -> str:
    return bot_settings.get(key, DEFAULT_SETTINGS.get(key, ""))

def set_S(client_ref: Client, key: str, value: str) -> None:
    bot_settings[key] = str(value)
    asyncio.create_task(save_settings(client_ref))

def is_spoiler_on() -> bool:
    return S("spoiler") == "on"

def is_protect_on() -> bool:
    return S("protect_content") == "on"

def get_password() -> str:
    return S("global_password")

def get_auto_del() -> int:
    v = S("auto_delete")
    return int(v) if str(v).isdigit() and int(v) > 0 else 0

def get_force_subs() -> List[str]:
    v = S("force_sub")
    return [c.strip() for c in v.split(",") if c.strip()]

def get_admins() -> List[int]:
    v = S("admins")
    try:
        ids = [int(x.strip()) for x in v.split(",") if x.strip()]
        return ids or [OWNER_ID]
    except Exception:
        return [OWNER_ID]

def is_admin(uid: int) -> bool:
    return uid == OWNER_ID or uid in get_admins()

def is_banned(uid: int) -> bool:
    cursor.execute("SELECT 1 FROM banned_users WHERE user_id=?", (uid,))
    return cursor.fetchone() is not None

def db_add_user(user: Any) -> None:
    try:
        first = user.first_name or ""
        last = user.last_name or ""
        name = (first + " " + last).strip() or "کاربر"
        cursor.execute(
            "INSERT OR IGNORE INTO users (user_id, username, full_name) VALUES (?, ?, ?)",
            (user.id, user.username, name),
        )
        conn.commit()
    except Exception:
        pass

async def admin_filter_fn(_, __, m: Message) -> bool:
    return bool(m.from_user and is_admin(m.from_user.id))

admin_only = filters.create(admin_filter_fn)

# =====================================================
# Force subscription
# =====================================================
async def get_chat_invite(client: Client, chat_id: Any) -> Tuple[str, str]:
    try:
        chat = await client.get_chat(chat_id)
        title = chat.title or chat.first_name or "کانال/گروه"
        if chat.username:
            return f"https://t.me/{chat.username}", title
        if chat.invite_link:
            return chat.invite_link, title
        link = await client.export_chat_invite_link(chat_id)
        return link, title
    except Exception:
        return "https://t.me/", str(chat_id)

async def check_membership(client: Client, user_id: int) -> Tuple[bool, List[Dict[str, str]]]:
    channels = get_force_subs()
    if not channels:
        return True, []
    not_joined = []
    for ch in channels:
        chat_id = parse_chat_id(ch)
        try:
            mb = await client.get_chat_member(chat_id, user_id)
            if mb.status in [enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED]:
                link, title = await get_chat_invite(client, chat_id)
                not_joined.append({"link": link, "title": title, "id": str(ch)})
        except UserNotParticipant:
            link, title = await get_chat_invite(client, chat_id)
            not_joined.append({"link": link, "title": title, "id": str(ch)})
        except Exception as e:
            logger.warning("check_membership %s: %s", ch, e)
    return len(not_joined) == 0, not_joined

# =====================================================
# Keyboards
# =====================================================
def kb_admin_panel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📄 آپلود تکی", callback_data="upload_single"),
            InlineKeyboardButton("📁 آپلود گروهی", callback_data="upload_group"),
        ],
        [
            InlineKeyboardButton("🔗 جوین اجباری", callback_data="manage_fsub"),
            InlineKeyboardButton("📋 تایید اجباری", callback_data="manage_task"),
        ],
        [
            InlineKeyboardButton(f"🛡 اسپویلر: {'✅' if is_spoiler_on() else '❌'}", callback_data="toggle_spoiler"),
            InlineKeyboardButton(f"🔒 حفاظت: {'✅' if is_protect_on() else '❌'}", callback_data="toggle_protect"),
        ],
        [InlineKeyboardButton(f"📝 کپشن همه: {'✅' if S('caption_all_files') == 'on' else '❌'}", callback_data="toggle_caption_all")],
        [
            InlineKeyboardButton("🔑 پسورد سراسری", callback_data="set_global_pass"),
            InlineKeyboardButton("⏱ حذف خودکار", callback_data="set_auto_delete"),
        ],
        [
            InlineKeyboardButton("📝 مدیریت متن‌ها", callback_data="text_settings"),
            InlineKeyboardButton("👥 مدیریت کاربران", callback_data="manage_users"),
        ],
        [
            InlineKeyboardButton("📢 ارسال همگانی پیشرفته", callback_data="broadcast"),
            InlineKeyboardButton("👮 مدیریت ادمین‌ها", callback_data="manage_admins"),
        ],
        [
            InlineKeyboardButton(f"🔧 تعمیر: {'✅' if S('maintenance') == 'on' else '❌'}", callback_data="toggle_maintenance"),
            InlineKeyboardButton("📥 وارد کردن تنظیمات", callback_data="import_settings"),
        ],
        [
            InlineKeyboardButton("🗄 وارد کردن دیتابیس", callback_data="import_db"),
            InlineKeyboardButton("💾 بکاپ فوری", callback_data="backup_now"),
        ],
        [InlineKeyboardButton("📊 آمار ربات", callback_data="bot_stats")],
    ])

def kb_text_settings() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ متن استارت", callback_data="set_text_start")],
        [InlineKeyboardButton("✏️ متن جوین اجباری", callback_data="set_text_force")],
        [InlineKeyboardButton("✏️ متن درخواست پسورد", callback_data="set_text_pass")],
        [InlineKeyboardButton("✏️ متن کپشن فایل", callback_data="set_text_file")],
        [InlineKeyboardButton("✏️ متن بعد از فایل", callback_data="set_text_after_file")],
        [InlineKeyboardButton("✏️ متن رمز اشتباه", callback_data="set_text_wrong_pass")],
        [InlineKeyboardButton("✏️ متن تعمیرگاه", callback_data="set_text_maintenance")],
        [InlineKeyboardButton("✏️ متن سازنده /creator", callback_data="set_text_creator")],
        [InlineKeyboardButton("🔑 تعداد تلاش پسورد", callback_data="set_max_retries")],
        [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")],
    ])

def kb_force_sub() -> Tuple[str, InlineKeyboardMarkup]:
    chs = get_force_subs()
    text = "🔗 *مدیریت عضویت اجباری*\n\n"
    text += "\n".join([f"{i}. `{c}`" for i, c in enumerate(chs, 1)]) if chs else "هیچ کانالی تنظیم نشده."
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ افزودن", callback_data="add_fsub"), InlineKeyboardButton("➖ حذف", callback_data="remove_fsub")],
        [InlineKeyboardButton("🗑 حذف همه", callback_data="clear_fsub")],
        [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")],
    ])
    return text, markup

def kb_task() -> Tuple[str, InlineKeyboardMarkup]:
    st = S("task_active") == "on"
    text = f"📋 *تأیید اجباری*\n\nوضعیت: {'✅ فعال' if st else '❌ غیرفعال'}\n\n"
    text += f"📝 متن: `{S('task_text')}`\n\n🔘 دکمه: `{S('task_button_text')}`"
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ متن", callback_data="set_task_text"), InlineKeyboardButton("✏️ دکمه", callback_data="set_task_btn")],
        [InlineKeyboardButton(f"⚡ {'خاموش' if st else 'روشن'} کردن", callback_data="toggle_task")],
        [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")],
    ])
    return text, markup

def kb_group_upload() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ اتمام و دریافت لینک", callback_data="finish_group_upload")],
        [InlineKeyboardButton("❌ لغو", callback_data="cancel_group_upload")],
    ])

def kb_manage_users() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚫 مسدودسازی", callback_data="ban_user"), InlineKeyboardButton("✅ رفع مسدودی", callback_data="unban_user")],
        [InlineKeyboardButton("📋 لیست مسدودها", callback_data="list_banned")],
        [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")],
    ])

def kb_manage_admins() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ افزودن ادمین", callback_data="add_admin"), InlineKeyboardButton("➖ حذف ادمین", callback_data="remove_admin")],
        [InlineKeyboardButton("📋 لیست ادمین‌ها", callback_data="list_admins")],
        [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")],
    ])

def kb_check_sub(payload: str, not_joined: List[Dict[str, str]]) -> InlineKeyboardMarkup:
    buttons = [[InlineKeyboardButton(f"🔔 {c['title']}", url=c["link"])] for c in not_joined]
    buttons.append([InlineKeyboardButton("✅ بررسی عضویت", callback_data=f"check_sub_{payload}")])
    return InlineKeyboardMarkup(buttons)

# =====================================================
# File sending
# =====================================================
async def smart_send_file(
    client: Client,
    user_id: int,
    from_chat: Any,
    msg_id: int,
    caption: str = "",
    spoiler: bool = False,
    protect: bool = False,
    views: Optional[int] = None,
) -> Optional[Message]:
    try:
        src = await client.get_messages(from_chat, msg_id)
        if not src or getattr(src, "empty", False):
            await client.send_message(user_id, "❌ فایل یافت نشد.")
            return None
        pc = protect or is_protect_on()
        final_caption = caption or src.caption or ""
        if views is not None and (src.media or final_caption):
            final_caption = f"👀تعداد بازدید: {views}\n{final_caption}" if final_caption else f"👀تعداد بازدید: {views}"
        if spoiler:
            logger.info(
                "🛡 spoiler send: msg_id=%s photo=%s video=%s animation=%s document=%s mime=%s",
                msg_id,
                bool(src.photo),
                bool(src.video),
                bool(src.animation),
                bool(src.document),
                getattr(src.document, "mime_type", None) if src.document else None,
            )
        if spoiler and src.photo:
            return await client.send_photo(
                chat_id=user_id,
                photo=src.photo.file_id,
                caption=final_caption,
                has_spoiler=True,
                protect_content=pc,
            )
        if spoiler and src.video:
            return await client.send_video(
                chat_id=user_id,
                video=src.video.file_id,
                caption=final_caption,
                duration=src.video.duration,
                width=src.video.width,
                height=src.video.height,
                supports_streaming=True,
                has_spoiler=True,
                protect_content=pc,
            )
        if spoiler and src.animation:
            return await client.send_animation(
                chat_id=user_id,
                animation=src.animation.file_id,
                caption=final_caption,
                has_spoiler=True,
                protect_content=pc,
            )
        if spoiler and src.document and (src.document.mime_type or "").startswith("video/"):
            try:
                return await client.send_video(
                    chat_id=user_id,
                    video=src.document.file_id,
                    caption=final_caption,
                    supports_streaming=True,
                    has_spoiler=True,
                    protect_content=pc,
                )
            except Exception as e:
                logger.warning("send document-as-video with spoiler failed: %s", e)
        if src.text and not src.media:
            return await client.send_message(user_id, final_caption or src.text, protect_content=pc)
        return await src.copy(chat_id=user_id, caption=final_caption or None, protect_content=pc)
    except FloodWait as fw:
        await asyncio.sleep(fw.value)
        return await smart_send_file(client, user_id, from_chat, msg_id, caption, spoiler, protect, views)
    except Exception as e:
        logger.error("smart_send_file error: %s", e)
        await client.send_message(user_id, f"❌ خطا: `{e}`")
        return None

def extract_group_file_ids(text: str) -> List[int]:
    if not text:
        return []
    clean = text.replace("`", "").strip()
    decoder = json.JSONDecoder()
    for i, ch in enumerate(clean):
        if ch != "{":
            continue
        try:
            obj, end = decoder.raw_decode(clean[i:])
            if isinstance(obj, dict) and isinstance(obj.get("files"), list):
                out = []
                for x in obj.get("files", []):
                    try:
                        out.append(int(x))
                    except Exception:
                        pass
                return out
        except Exception:
            continue
    import re
    m = re.search(r'"files"\s*:\s*\[([^\]]+)\]', clean)
    if m:
        return [int(x) for x in re.findall(r"\d+", m.group(1))]
    return []

def get_views(payload: str) -> int:
    cursor.execute("SELECT views FROM file_views WHERE file_code=?", (str(payload),))
    row = cursor.fetchone()
    return int(row[0]) if row else 0

def increment_views(payload: str) -> int:
    payload = str(payload)
    cursor.execute("INSERT OR IGNORE INTO file_views (file_code, views) VALUES (?, 0)", (payload,))
    cursor.execute("UPDATE file_views SET views = views + 1 WHERE file_code=?", (payload,))
    conn.commit()
    return get_views(payload)

def kb_file_preview(payload: str, views: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎬 دیدن فایل‌ها", callback_data=f"view_file_{payload}")],
        [InlineKeyboardButton(f"👀 بازدید فعلی: {views}", callback_data=f"views_{payload}")],
    ])

async def send_file_preview(client: Client, chat_id: int, payload: str) -> None:
    views = get_views(payload)
    await client.send_message(
        chat_id,
        f"🎞 *پیش‌نمایش لینک فایل*\n\n"
        f"این بخش مخصوص ادمین است. برای دیدن فایل‌ها روی دکمه زیر بزنید.\n\n"
        f"👀 بازدید فعلی: `{views}`",
        reply_markup=kb_file_preview(payload, views),
    )

async def deliver_files(client: Client, user_id: int, payload: str) -> None:
    spoiler = is_spoiler_on()
    protect = is_protect_on()
    del_time = get_auto_del()
    caption = S("text_file_sent")
    caption_all = S("caption_all_files") == "on"
    new_views = increment_views(payload)
    file_msg_ids: List[int] = []
    try:
        db_msg = await client.get_messages(DB_CHANNEL_ID, int(payload))
    except Exception as e:
        await client.send_message(user_id, f"❌ خطا: `{e}`")
        return
    text = db_msg.text or db_msg.caption or ""
    if db_msg and text and GROUP_TAG in text:
        msg_ids = extract_group_file_ids(text)
        if not msg_ids:
            logger.warning("group parse failed for payload=%s text=%r", payload, text[:1000])
            await client.send_message(user_id, "❌ خطا در خواندن گروه: لیست فایل‌ها پیدا نشد.")
            return
        for i, mid in enumerate(msg_ids):
            cap = caption if (i == 0 or caption_all) else ""
            sent = await smart_send_file(client, user_id, DB_CHANNEL_ID, int(mid), cap, spoiler, protect, new_views)
            if sent:
                file_msg_ids.append(sent.id)
            await asyncio.sleep(0.3)
    else:
        sent = await smart_send_file(client, user_id, DB_CHANNEL_ID, int(payload), caption, spoiler, protect, new_views)
        if sent:
            file_msg_ids.append(sent.id)
    after = S("text_after_file")
    if after.strip():
        await client.send_message(user_id, after)
    if del_time > 0 and file_msg_ids:
        asyncio.create_task(auto_delete(client, user_id, file_msg_ids, del_time))
    try:
        cursor.execute("INSERT INTO file_logs (file_code, user_id) VALUES (?, ?)", (payload, user_id))
        conn.commit()
    except Exception:
        pass

async def auto_delete(client: Client, chat_id: int, msg_ids: List[int], delay: int) -> None:
    await asyncio.sleep(delay)
    try:
        await client.delete_messages(chat_id, msg_ids)
    except Exception as e:
        logger.warning("auto_delete error: %s", e)

# =====================================================
# /start
# =====================================================
@app.on_message(filters.private, group=-1)
async def debug_private_updates(client: Client, message: Message) -> None:
    try:
        logger.info(
            "📩 update private from=%s username=%s text=%r media=%s",
            message.from_user.id if message.from_user else None,
            message.from_user.username if message.from_user else None,
            message.text or message.caption or "",
            bool(message.media),
        )
    except Exception:
        pass

@app.on_callback_query(group=-1)
async def debug_callback_updates(client: Client, cb: CallbackQuery) -> None:
    try:
        logger.info("🔘 callback from=%s data=%r", cb.from_user.id, cb.data)
    except Exception:
        pass

@app.on_message(filters.command("ping") & filters.private)
async def ping_cmd(client: Client, message: Message) -> None:
    await message.reply("pong ✅")

@app.on_message(filters.command("start") & filters.private)
async def start_cmd(client: Client, message: Message) -> None:
    uid = message.from_user.id
    if is_banned(uid):
        await message.reply(S("text_banned"))
        return
    if S("maintenance") == "on" and not is_admin(uid):
        await message.reply(S("maintenance_text"))
        return
    db_add_user(message.from_user)
    if len(message.command) > 1:
        payload = message.command[1]
        if not payload.isdigit():
            await message.reply("❌ لینک نامعتبر است.")
            return
        is_joined, not_joined = await check_membership(client, uid)
        if not is_joined:
            txt = S("text_force_sub")
            for i, ch in enumerate(not_joined, 1):
                txt += f"\n{i}. 📌 *{ch['title']}*"
            await message.reply(txt, reply_markup=kb_check_sub(payload, not_joined))
            return
        if S("task_active") == "on" and S("task_text"):
            await message.reply(S("task_text"), reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(S("task_button_text") or "📥 دریافت", callback_data=f"task_done_{payload}")
            ]]))
            return
        if get_password():
            pass_attempts[uid] = 0
            admin_states[uid] = {"state": "awaiting_password", "payload": payload}
            await message.reply(S("text_password"), reply_markup=ForceReply(selective=True))
            return
        await send_file_preview(client, uid, payload) if is_admin(uid) else await deliver_files(client, uid, payload)
        return
    if is_admin(uid):
        await message.reply("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
    else:
        await message.reply(S("text_start"))

@app.on_message(filters.command("creator") & filters.private)
async def creator_cmd(client: Client, message: Message) -> None:
    if is_banned(message.from_user.id):
        await message.reply(S("text_banned"))
        return
    await message.reply(S("text_creator"))

# =====================================================
# Callback handler
# =====================================================
@app.on_callback_query()
async def cb_handler(client: Client, cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    data = cb.data or ""
    if data.startswith("views_"):
        payload = data[len("views_"):]
        await cb.answer(f"👀 تعداد بازدید: {get_views(payload)}", show_alert=True)
        return
    if data.startswith("view_file_"):
        payload = data[len("view_file_"):]
        if not is_admin(uid):
            await cb.answer("❌ این دکمه فقط برای ادمین است.", show_alert=True)
            return
        try:
            await cb.message.edit_text(
                f"⏳ در حال ارسال فایل...\n\n👀 بازدید فعلی: `{get_views(payload)}`"
            )
        except Exception:
            pass
        await deliver_files(client, uid, payload)
        try:
            await cb.message.edit_text(
                f"✅ فایل ارسال شد.\n\n👀 بازدید جدید: `{get_views(payload)}`",
                reply_markup=kb_file_preview(payload, get_views(payload)),
            )
        except Exception:
            pass
        return
    if not is_admin(uid):
        if data.startswith("check_sub_"):
            payload = data[len("check_sub_"):]
            is_joined, not_joined = await check_membership(client, uid)
            if is_joined:
                try:
                    await cb.message.delete()
                except Exception:
                    pass
                if S("task_active") == "on":
                    await client.send_message(uid, S("task_text"), reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton(S("task_button_text") or "📥 دریافت", callback_data=f"task_done_{payload}")
                    ]]))
                    return
                if get_password():
                    pass_attempts[uid] = 0
                    admin_states[uid] = {"state": "awaiting_password", "payload": payload}
                    await client.send_message(uid, S("text_password"), reply_markup=ForceReply(selective=True))
                    return
                await send_file_preview(client, uid, payload) if is_admin(uid) else await deliver_files(client, uid, payload)
            else:
                await cb.answer("❌ هنوز عضو نشده‌اید!", show_alert=True)
                txt = S("text_force_sub")
                for i, ch in enumerate(not_joined, 1):
                    txt += f"\n{i}. 📌 *{ch['title']}*"
                try:
                    await cb.message.edit_text(txt, reply_markup=kb_check_sub(payload, not_joined))
                except MessageNotModified:
                    pass
        elif data.startswith("task_done_"):
            payload = data[len("task_done_"):]
            try:
                await cb.message.edit_reply_markup(None)
            except Exception:
                pass
            if get_password():
                pass_attempts[uid] = 0
                admin_states[uid] = {"state": "awaiting_password", "payload": payload}
                await client.send_message(uid, S("text_password"), reply_markup=ForceReply(selective=True))
            else:
                await send_file_preview(client, uid, payload) if is_admin(uid) else await deliver_files(client, uid, payload)
        return
    try:
        await cb.answer()
        if data == "admin_panel":
            await cb.message.edit_text("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
        elif data == "import_settings":
            prompt_msg = await cb.message.reply(
                "📥 *وارد کردن تنظیمات*\n\nمتن تنظیمات قدیمی را بفرستید.\n(همان پیامی که از کانال کپی کردید)",
                reply_markup=ForceReply(selective=True),
            )
            admin_states[uid] = {"state": "import_settings", "prompt_id": prompt_msg.id}
        elif data == "import_db":
            prompt_msg = await cb.message.reply(
                "🗄 *وارد کردن دیتابیس*\n\nفایل `ultrabot_db_backup.json` را بفرستید یا متن `#ULTRABOT_DB` قدیمی را کپی کنید و بفرستید.",
                reply_markup=ForceReply(selective=True),
            )
            admin_states[uid] = {"state": "import_db", "prompt_id": prompt_msg.id}
        elif data == "backup_now":
            await save_db(client)
            await cb.message.reply(f"✅ بکاپ دیتابیس ساخته شد.\n\nDB_MSG_ID: `{db_msg_id}`\nSETTINGS_MSG_ID: `{settings_msg_id}`")
        elif data == "bot_stats":
            cursor.execute("SELECT COUNT(*) FROM users")
            tu = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM file_logs")
            ts = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM banned_users")
            tb = cursor.fetchone()[0]
            txt = (
                f"📊 *آمار ربات*\n\n"
                f"👥 کاربران: `{tu}`\n"
                f"📤 ارسال فایل: `{ts}`\n"
                f"🚫 مسدود: `{tb}`\n"
                f"🔗 کانال‌های اجباری: `{len(get_force_subs())}`\n"
                f"🛡 اسپویلر: `{'روشن' if is_spoiler_on() else 'خاموش'}`\n"
                f"🔒 حفاظت: `{'روشن' if is_protect_on() else 'خاموش'}`\n"
                f"📝 کپشن همه: `{'روشن' if S('caption_all_files') == 'on' else 'خاموش'}`\n"
                f"⏱ حذف خودکار: `{get_auto_del()}s`\n"
                f"🔑 پسورد: `{'دارد' if get_password() else 'ندارد'}`\n"
                f"🔁 تلاش پسورد: `{S('max_retries_pass')}` بار\n"
                f"💾 تنظیمات msg_id: `{settings_msg_id}`\n"
                f"🗄 دیتابیس msg_id: `{db_msg_id}`"
            )
            await cb.message.edit_text(txt, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")]]))
        elif data == "text_settings":
            await cb.message.edit_text("📝 *مدیریت متن‌ها:*", reply_markup=kb_text_settings())
        elif data == "manage_fsub":
            txt, markup = kb_force_sub()
            await cb.message.edit_text(txt, reply_markup=markup)
        elif data == "manage_task":
            txt, markup = kb_task()
            await cb.message.edit_text(txt, reply_markup=markup)
        elif data == "manage_users":
            await cb.message.edit_text("👥 *مدیریت کاربران:*", reply_markup=kb_manage_users())
        elif data == "manage_admins":
            admins = get_admins()
            txt = "👮 *مدیریت ادمین‌ها*\n\n"
            txt += "\n".join([f"• `{a}`" for a in admins]) or "هیچ ادمینی ثبت نشده."
            await cb.message.edit_text(txt, reply_markup=kb_manage_admins())
        elif data == "toggle_spoiler":
            set_S(client, "spoiler", "off" if is_spoiler_on() else "on")
            await cb.message.edit_text("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
        elif data == "toggle_protect":
            set_S(client, "protect_content", "off" if is_protect_on() else "on")
            await cb.message.edit_text("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
        elif data == "toggle_maintenance":
            set_S(client, "maintenance", "off" if S("maintenance") == "on" else "on")
            await cb.message.edit_text("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
        elif data == "toggle_task":
            set_S(client, "task_active", "off" if S("task_active") == "on" else "on")
            txt, markup = kb_task()
            await cb.message.edit_text(txt, reply_markup=markup)
        elif data == "toggle_caption_all":
            set_S(client, "caption_all_files", "off" if S("caption_all_files") == "on" else "on")
            await cb.message.edit_text("⚙️ *پنل مدیریت:*", reply_markup=kb_admin_panel())
        elif data == "clear_fsub":
            set_S(client, "force_sub", "")
            txt, markup = kb_force_sub()
            await cb.message.edit_text(txt, reply_markup=markup)
        elif data == "upload_single":
            admin_states[uid] = {"state": "awaiting_single_file"}
            await cb.message.reply("📄 فایل/عکس/ویدیو/متن خود را ارسال کنید:")
        elif data == "upload_group":
            admin_states[uid] = {"state": "awaiting_group_file", "msg_ids": []}
            await cb.message.reply("📁 فایل‌ها را ارسال کنید:", reply_markup=kb_group_upload())
        elif data == "finish_group_upload":
            st = admin_states.get(uid, {})
            if st.get("state") == "awaiting_group_file" and st.get("msg_ids"):
                msg_ids = st["msg_ids"]
                group_data = json.dumps({"files": msg_ids})
                grp_msg = await client.send_message(DB_CHANNEL_ID, f"{GROUP_TAG}\n{group_data}")
                file_link = f"https://t.me/{BOT_USERNAME}?start={grp_msg.id}"
                try:
                    await client.edit_message_text(DB_CHANNEL_ID, grp_msg.id, f"{GROUP_TAG} | 🔗 {file_link}\n{group_data}")
                except Exception:
                    pass
                await cb.message.reply(
                    f"✅ *{len(msg_ids)} فایل ذخیره شد!*\n\n🔗 لینک:`{file_link}`",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📤 اشتراک‌گذاری", url=f"https://t.me/share/url?url={file_link}")]])
                )
                admin_states.pop(uid, None)
            else:
                await cb.answer("❌ فایلی دریافت نشده!", show_alert=True)
        elif data == "cancel_group_upload":
            admin_states.pop(uid, None)
            await cb.message.reply("❌ لغو شد.")
        elif data == "list_banned":
            cursor.execute("SELECT user_id, reason FROM banned_users LIMIT 50")
            rows = cursor.fetchall()
            txt = "🚫 *مسدودشدگان:*\n\n" if rows else "✅ هیچ کاربری مسدود نشده."
            for r in rows:
                txt += f"• `{r[0]}` — {r[1] or 'بدون دلیل'}\n"
            await cb.message.edit_text(txt, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="manage_users")]]))
        elif data == "list_admins":
            admins = get_admins()
            txt = "👮 *لیست ادمین‌ها:*\n\n"
            txt += f"👑 مالک: `{OWNER_ID}`\n"
            for a in admins:
                if a != OWNER_ID:
                    txt += f"• `{a}`\n"
            await cb.message.edit_text(txt, reply_markup=kb_manage_admins())
        elif data in (
            "set_text_start", "set_text_force", "set_text_pass", "set_text_file",
            "set_text_after_file", "set_text_wrong_pass", "set_text_maintenance",
            "set_text_creator", "set_global_pass", "set_auto_delete", "set_max_retries",
            "add_fsub", "remove_fsub", "add_admin", "remove_admin", "broadcast",
            "set_task_text", "set_task_btn", "ban_user", "unban_user",
        ):
            prompts = {
                "set_text_start": "✏️ متن استارت:",
                "set_text_force": "✏️ متن جوین اجباری:",
                "set_text_pass": "✏️ متن درخواست پسورد:",
                "set_text_file": "✏️ متن کپشن فایل:",
                "set_text_after_file": "✏️ متن بعد از فایل:\n⚠️ این پیام هیچوقت حذف نمیشه.",
                "set_text_wrong_pass": "✏️ متن رمز اشتباه:",
                "set_text_maintenance": "✏️ متن تعمیرگاه:",
                "set_text_creator": f"✏️ متن /creator:\n\nفعلی: `{S('text_creator')}`",
                "set_global_pass": "🔑 پسورد جدید (0 = حذف):",
                "set_auto_delete": f"⏱ زمان حذف فایل‌ها (ثانیه) | 0=خاموش\nفعلی: {get_auto_del()}s",
                "set_max_retries": f"🔑 تعداد تلاش پسورد:\nفعلی: `{S('max_retries_pass')}` بار",
                "add_fsub": "➕ آیدی کانال/گروه: `@channel` یا `-100123456789`",
                "remove_fsub": "➖ آیدی برای حذف:",
                "add_admin": "👤 آیدی عددی ادمین جدید:",
                "remove_admin": "➖ آیدی عددی ادمینی که می‌خواهید حذف شود:",
                "broadcast": "📢 *ارسال همگانی پیشرفته*\n\nپیام خود (متن، عکس، ویدیو، فایل یا هر رسانه‌ای) را ارسال کنید.\n• ارسال در دسته‌های ۳۰ تایی ایمن\n• گزارش پیشرفت خودکار هر ۵ درصد\n• حذف خودکار کاربران بلاک کرده یا دیلیت‌اکانت از دیتابیس\n\nبرای لغو کلمه `cancel` را بفرستید.",
                "set_task_text": "✏️ متن تأیید:",
                "set_task_btn": "✏️ متن دکمه:",
                "ban_user": "🚫 آیدی برای مسدودسازی:",
                "unban_user": "✅ آیدی برای رفع مسدودی:",
            }
            prompt_msg = await cb.message.reply(prompts[data], reply_markup=ForceReply(selective=True))
            admin_states[uid] = {"state": data, "prompt_id": prompt_msg.id}
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error("cb_handler error: %s", e)
        try:
            await cb.answer(f"❌ خطا: {e}", show_alert=True)
        except Exception:
            pass

# =====================================================
# سیستم ارسال همگانی پیشرفته با پاک‌سازی خودکار دیتابیس
# =====================================================
def get_progress_bar(percentage: int) -> str:
    """ساخت نوار پیشرفت گرافیکی"""
    filled = int(percentage // 10)
    empty = 10 - filled
    return "█" * filled + "░" * empty

async def run_broadcast_system(
    client: Client,
    admin_id: int,
    source_message: Message,
    status_msg: Message
) -> None:
    """
    سیستم پیام همگانی بهینه‌شده با دسته‌های موازی (Batch):
    - گزارش پیشرفت در هر ۵ درصد
    - حذف خودکار کاربرانی که ربات را بلاک کرده‌اند یا اکانتشان حذف شده از جدول SQLite و فایل بکاپ
    """
    cursor.execute("SELECT user_id FROM users")
    user_ids = [row[0] for row in cursor.fetchall()]
    total_users = len(user_ids)

    if total_users == 0:
        await status_msg.edit_text("❌ هیچ کاربری در دیتابیس یافت نشد.")
        return

    BATCH_SIZE = 30  # تعداد پیام همزمان در هر دسته
    success_count = 0
    fail_count = 0
    removed_count = 0
    processed_count = 0
    last_reported_percent = -1

    start_time = time.time()

    await status_msg.edit_text(
        f"⏳ *آغاز ارسال همگانی و پاک‌سازی دیتابیس...*\n"
        f"👥 تعداد کل کاربران: `{total_users:,}` نفر\n"
        f"📦 اندازه هر دسته: `{BATCH_SIZE}` کاربر\n"
        f"⚡️ سرعت مجاز تلگرام: تا ۳۰ پیام در ثانیه"
    )

    for i in range(0, total_users, BATCH_SIZE):
        batch = user_ids[i:i + BATCH_SIZE]

        async def _send_to_user(target_uid: int) -> Tuple[int, int]:
            """
            خروجی: (success_flag, removed_flag)
            - (1, 0): ارسال موفق
            - (0, 1): کاربر بلاک کرده یا دیلیت اکانت است (و از دیتابیس حذف شد)
            - (0, 0): خطای موقت یا نامشخص
            """
            try:
                await source_message.copy(chat_id=target_uid)
                return (1, 0)
            except FloodWait as fw:
                await asyncio.sleep(fw.value)
                try:
                    await source_message.copy(chat_id=target_uid)
                    return (1, 0)
                except (UserIsBlocked, InputUserDeactivated, UserDeactivated, UserDeactivatedBan, PeerIdInvalid, Forbidden):
                    cursor.execute("DELETE FROM users WHERE user_id=?", (target_uid,))
                    return (0, 1)
                except Exception:
                    return (0, 0)
            except (UserIsBlocked, InputUserDeactivated, UserDeactivated, UserDeactivatedBan, PeerIdInvalid, Forbidden):
                # کاربر ربات را بلاک کرده یا اکانتش حذف شده -> حذف از جدول کاربران
                cursor.execute("DELETE FROM users WHERE user_id=?", (target_uid,))
                return (0, 1)
            except Exception:
                return (0, 0)

        # ارسال همزمان به همه کاربران داخل این دسته
        results = await asyncio.gather(*[_send_to_user(uid) for uid in batch])
        
        batch_success = sum(r[0] for r in results)
        batch_removed = sum(r[1] for r in results)
        batch_fail = len(results) - batch_success
        
        success_count += batch_success
        fail_count += batch_fail
        removed_count += batch_removed
        processed_count += len(batch)

        # ذخیره تغییرات حذف در دیتابیس RAM
        if batch_removed > 0:
            conn.commit()

        # محاسبه درصد پیشرفت
        current_percent = int((processed_count / total_users) * 100)
        
        # به‌روزرسانی وضعیت در هر ۵ درصد (یا در گام پایانی)
        if (current_percent // 5) * 5 > last_reported_percent or processed_count == total_users:
            last_reported_percent = (current_percent // 5) * 5
            elapsed_time = int(time.time() - start_time)
            speed = processed_count / max(1, elapsed_time)
            remaining_users = total_users - processed_count
            eta_seconds = int(remaining_users / speed) if speed > 0 else 0

            bar_str = get_progress_bar(current_percent)
            report_text = (
                f"📢 *در حال ارسال پیام همگانی...*\n\n"
                f"`[{bar_str}]` **{current_percent}%**\n\n"
                f"👤 کل کاربران: `{total_users:,}`\n"
                f"🔄 بررسی‌شده: `{processed_count:,}`\n"
                f"🟢 موفق: `{success_count:,}`\n"
                f"🔴 ناموفق: `{fail_count:,}`\n"
                f"🗑 حذف از دیتابیس (بلاک/دیلیت): `{removed_count:,}`\n\n"
                f"⏱ سپری‌شده: `{elapsed_time}s` | ⏳ باقی‌مانده: `~{eta_seconds}s`"
            )
            try:
                await status_msg.edit_text(report_text)
            except MessageNotModified:
                pass
            except FloodWait as fw:
                await asyncio.sleep(fw.value)
            except Exception as e:
                logger.warning("broadcast status update error: %s", e)

        # وقفه ایمن برای جلوگیری از محدودیت‌های تلگرام
        if i + BATCH_SIZE < total_users:
            await asyncio.sleep(0.5)

    total_time = int(time.time() - start_time)
    minutes = total_time // 60
    seconds = total_time % 60
    time_str = f"{minutes} دقیقه و {seconds} ثانیه" if minutes > 0 else f"{seconds} ثانیه"

    # اگر کاربرانی حذف شده‌اند، دیتابیس را بلافاصله در کانال بکاپ می‌گیریم تا فایل JSON هم پاک‌سازی شود
    if removed_count > 0:
        await status_msg.edit_text("⏳ *در حال ذخیره دیتابیس پاک‌سازی‌شده در کانال بکاپ...*")
        try:
            await save_db(client)
        except Exception as e:
            logger.warning("save_db after broadcast failed: %s", e)

    final_text = (
        f"✅ *ارسال پیام همگانی و پاک‌سازی دیتابیس به پایان رسید!*\n\n"
        f"👥 کل کاربران اولیه: `{total_users:,}` نفر\n"
        f"🟢 ارسال موفق: `{success_count:,}`\n"
        f"🔴 ناموفق: `{fail_count:,}`\n"
        f"🗑 **حذف‌شده از دیتابیس و فایل بکاپ (بلاک/دیلیت اکانت):** `{removed_count:,}` کاربر\n"
        f"⏱ زمان کل ارسال: `{time_str}`\n\n"
        f"📌 نرخ مؤثر سرعت: `~{int(total_users / max(1, total_time))}` پیام/ثانیه"
    )
    await status_msg.edit_text(final_text, reply_markup=kb_admin_panel())

# =====================================================
# Admin broadcast & message handler (Supports All Media)
# =====================================================
@app.on_message(filters.private & ~filters.command(["start", "creator"]) & admin_only)
async def admin_all_messages_handler(client: Client, message: Message) -> None:
    uid = message.from_user.id
    st = admin_states.get(uid, {})
    state = st.get("state")
    pid = st.get("prompt_id")
    txt = (message.text or "").strip()

    async def done(text: str, markup: Optional[InlineKeyboardMarkup]) -> None:
        try:
            if pid:
                await client.edit_message_text(uid, pid, text, reply_markup=markup)
                await message.delete()
            else:
                await message.reply(text, reply_markup=markup)
        except Exception:
            await message.reply(text, reply_markup=markup)

    if not state:
        return

    # هندل کردن ارسال همگانی (پشتیبانی از متن، عکس، ویدیو، فایل و...)
    if state == "broadcast":
        if txt.lower() == "cancel":
            admin_states.pop(uid, None)
            await done("❌ ارسال همگانی لغو شد.", kb_admin_panel())
            return
        admin_states.pop(uid, None)
        status_msg = await message.reply("⏳ *در حال آماده‌سازی ارسال همگانی...*")
        asyncio.create_task(run_broadcast_system(client, uid, message, status_msg))
        return

    if state == "import_settings" and txt:
        admin_states.pop(uid, None)
        wait = await message.reply("⏳ در حال وارد کردن تنظیمات...")
        ok = await import_settings_from_text(client, txt)
        if ok:
            await wait.edit_text("✅ *تنظیمات با موفقیت وارد شد!*", reply_markup=kb_admin_panel())
        else:
            await wait.edit_text("❌ *خطا در وارد کردن تنظیمات!*\n\nمطمئن شوید متن JSON صحیح است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")]]))
        return

    if state == "import_db":
        if message.document:
            admin_states.pop(uid, None)
            wait = await message.reply("⏳ در حال خواندن فایل دیتابیس...")
            try:
                path = await client.download_media(message, file_name="imported_ultrabot_db.json")
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                try:
                    os.remove(path)
                except Exception:
                    pass
                ok = await import_db_from_text(client, content)
                if ok:
                    await wait.edit_text(f"✅ *دیتابیس با موفقیت از فایل وارد شد!*\n\nDB_MSG_ID جدید: `{db_msg_id}`", reply_markup=kb_admin_panel())
                else:
                    await wait.edit_text("❌ فایل دیتابیس معتبر نبود.", reply_markup=kb_admin_panel())
            except Exception as e:
                await wait.edit_text(f"❌ خطا در خواندن فایل: `{e}`", reply_markup=kb_admin_panel())
            return
        elif txt:
            admin_states.pop(uid, None)
            wait = await message.reply("⏳ در حال وارد کردن دیتابیس...")
            ok = await import_db_from_text(client, txt)
            if ok:
                await wait.edit_text(f"✅ *دیتابیس با موفقیت وارد شد!*\n\nDB_MSG_ID جدید: `{db_msg_id}`", reply_markup=kb_admin_panel())
            else:
                await wait.edit_text("❌ *خطا در وارد کردن دیتابیس!*\n\nفایل JSON یا متن #ULTRABOT_DB معتبر نیست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="admin_panel")]]))
            return

    # هندل آپلود فایل تکی یا گروهی
    if state in ("awaiting_single_file", "awaiting_group_file"):
        try:
            copied = await message.copy(chat_id=DB_CHANNEL_ID)
            mid = copied.id
            if state == "awaiting_single_file":
                link = f"https://t.me/{BOT_USERNAME}?start={mid}"
                try:
                    await client.send_message(DB_CHANNEL_ID, f"🔗 {link}", reply_to_message_id=mid)
                except Exception:
                    pass
                await message.reply(
                    f"✅ *ذخیره شد!*\n\n🔗 لینک:`{link}`",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📤 اشتراک‌گذاری", url=f"https://t.me/share/url?url={link}")]])
                )
                admin_states.pop(uid, None)
            elif state == "awaiting_group_file":
                st.setdefault("msg_ids", []).append(mid)
                admin_states[uid] = st
                await message.reply(f"✅ فایل/پیام *{len(st['msg_ids'])}* دریافت شد.", reply_markup=kb_group_upload())
        except Exception as e:
            await message.reply(f"❌ خطا: `{e}`")
        return

    # سایر تنظیمات متنی ادمین
    text_map = {
        "set_text_start": ("text_start", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_force": ("text_force_sub", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_pass": ("text_password", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_file": ("text_file_sent", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_after_file": ("text_after_file", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_wrong_pass": ("text_wrong_pass", "✅ ذخیره شد.", kb_text_settings()),
        "set_text_maintenance": ("maintenance_text", "✅ ذخیره شد.", kb_admin_panel()),
        "set_text_creator": ("text_creator", "✅ ذخیره شد.", kb_text_settings()),
        "set_task_text": ("task_text", None, None),
        "set_task_btn": ("task_button_text", None, None),
    }

    if state in text_map and txt:
        key, ok_msg, markup = text_map[state]
        set_S(client, key, txt)
        admin_states.pop(uid, None)
        if state in ("set_task_text", "set_task_btn"):
            t2, m2 = kb_task()
            await done(t2, m2)
        else:
            await done(ok_msg, markup)
    elif state == "set_global_pass":
        new_pass = "" if txt == "0" else txt
        set_S(client, "global_password", new_pass)
        admin_states.pop(uid, None)
        await done(f"✅ پسورد {'حذف' if not new_pass else 'تنظیم'} شد.", kb_admin_panel())
    elif state == "set_auto_delete":
        if txt.isdigit():
            set_S(client, "auto_delete", txt)
            admin_states.pop(uid, None)
            s = f"{txt} ثانیه" if int(txt) > 0 else "خاموش"
            await done(f"✅ حذف خودکار فایل‌ها: *{s}*\n📌 پیام هشدار باقی میمونه.", kb_admin_panel())
        else:
            await message.reply("❌ فقط عدد بفرستید:")
    elif state == "set_max_retries":
        if txt.isdigit() and int(txt) > 0:
            set_S(client, "max_retries_pass", txt)
            admin_states.pop(uid, None)
            await done(f"✅ تعداد تلاش: `{txt}` بار.", kb_text_settings())
        else:
            await message.reply("❌ عدد مثبت بفرستید:")
    elif state == "add_fsub":
        ch_id = parse_chat_id(txt)
        try:
            mb = await client.get_chat_member(ch_id, "me")
            if mb.status not in [enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER]:
                await message.reply("❌ ربات در آن کانال/گروه ادمین نیست!")
                return
        except UserNotParticipant:
            await message.reply("❌ ربات عضو نیست.")
            return
        except Exception as e:
            await message.reply(f"❌ {e}")
            return
        chs = get_force_subs()
        if str(ch_id) not in chs:
            chs.append(str(ch_id))
        set_S(client, "force_sub", ",".join(chs))
        admin_states.pop(uid, None)
        t2, m2 = kb_force_sub()
        await done(t2, m2)
    elif state == "remove_fsub":
        chs = get_force_subs()
        if txt in chs:
            chs.remove(txt)
        set_S(client, "force_sub", ",".join(chs))
        admin_states.pop(uid, None)
        t2, m2 = kb_force_sub()
        await done(t2, m2)
    elif state == "add_admin":
        if txt.isdigit():
            new_id = int(txt)
            admins = get_admins()
            if new_id not in admins:
                admins.append(new_id)
                set_S(client, "admins", ",".join(map(str, admins)))
            admin_states.pop(uid, None)
            await done(f"✅ ادمین `{new_id}` اضافه شد.", kb_manage_admins())
        else:
            await message.reply("❌ آیدی عددی بفرستید:")
    elif state == "remove_admin":
        if txt.isdigit():
            target = int(txt)
            if target == OWNER_ID:
                await message.reply("❌ مالک اصلی قابل حذف نیست.")
                return
            admins = [a for a in get_admins() if a != target]
            if OWNER_ID not in admins:
                admins.insert(0, OWNER_ID)
            set_S(client, "admins", ",".join(map(str, admins)))
            admin_states.pop(uid, None)
            await done(f"✅ ادمین `{target}` حذف شد.", kb_manage_admins())
        else:
            await message.reply("❌ آیدی عددی بفرستید:")
    elif state == "ban_user":
        if txt.isdigit():
            target = int(txt)
            cursor.execute("INSERT OR IGNORE INTO banned_users (user_id, reason) VALUES (?, ?)", (target, "توسط ادمین"))
            conn.commit()
            asyncio.create_task(save_db(client))
            admin_states.pop(uid, None)
            await done(f"✅ `{target}` مسدود شد.", kb_manage_users())
        else:
            await message.reply("❌ آیدی عددی بفرستید:")
    elif state == "unban_user":
        if txt.isdigit():
            target = int(txt)
            cursor.execute("DELETE FROM banned_users WHERE user_id=?", (target,))
            conn.commit()
            asyncio.create_task(save_db(client))
            admin_states.pop(uid, None)
            await done(f"✅ مسدودی `{target}` برداشته شد.", kb_manage_users())
        else:
            await message.reply("❌ آیدی عددی بفرستید:")

# =====================================================
# User password handler
# =====================================================
@app.on_message(filters.private & filters.text & ~filters.command(["start", "creator"]) & ~admin_only)
async def user_text_handler(client: Client, message: Message) -> None:
    uid = message.from_user.id
    if is_banned(uid):
        await message.reply(S("text_banned"))
        return
    st = admin_states.get(uid, {})
    if st.get("state") == "awaiting_password":
        payload = st.get("payload", "")
        max_try = int(S("max_retries_pass")) if str(S("max_retries_pass")).isdigit() else 5
        attempts = pass_attempts.get(uid, 0)
        if message.text == get_password():
            admin_states.pop(uid, None)
            pass_attempts.pop(uid, None)
            await send_file_preview(client, uid, payload) if is_admin(uid) else await deliver_files(client, uid, payload)
        else:
            attempts += 1
            pass_attempts[uid] = attempts
            if attempts >= max_try:
                admin_states.pop(uid, None)
                pass_attempts.pop(uid, None)
                await message.reply("🚫 *تلاش‌های مجاز تموم شد!*\n\nدوباره از لینک استفاده کنید.")
            else:
                await message.reply(f"{S('text_wrong_pass')}\n\n🔁 باقی‌مانده: `{max_try - attempts}`")

# =====================================================
# Run
# =====================================================
async def main() -> None:
    global BOT_USERNAME
    print("🔄 Connecting...")
    await app.start()
    me = await app.get_me()
    BOT_USERNAME = me.username or ""
    print(f"✅ Bot: @{BOT_USERNAME}")
    await load_settings(app)
    print(f"✅ Settings loaded msg_id={settings_msg_id}")
    await load_db(app)
    print(f"✅ DB loaded msg_id={db_msg_id}")
    try:
        ch = await app.get_chat(DB_CHANNEL_ID)
        print(f"✅ DB channel: {getattr(ch, 'title', DB_CHANNEL_ID)}")
    except Exception as e:
        print(f"⚠️ DB channel error: {e}")
        print("⚠️ Make sure the bot is admin in DB_CHANNEL_ID.")
    asyncio.create_task(periodic_db_backup(app))
    print("✅ Auto backup every 8.3 hours enabled.")
    print("🚀 Bot is ready!")
    print("─" * 40)
    await idle()
    await app.stop()

if __name__ == "__main__":
    asyncio.run(main())
