import os
import json
import asyncio
import html
from pathlib import Path
from aiohttp import web

CONFIG_FILE = Path("config.json")
REQUIRED = ["API_ID", "API_HASH", "BOT_TOKEN", "OWNER_ID", "DB_CHANNEL_ID"]
OPTIONAL = ["SETTINGS_MSG_ID", "DB_MSG_ID"]

bot_task = None
bot_error = ""
bot_started = False

def load_config_file():
    if not CONFIG_FILE.exists():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_config_file(data):
    CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def merged_config():
    cfg = load_config_file()
    result = {}
    for key in REQUIRED + OPTIONAL:
        result[key] = os.getenv(key) or str(cfg.get(key, "")).strip()
    return result

def has_full_config():
    cfg = merged_config()
    return all(str(cfg.get(k, "")).strip() for k in REQUIRED)

def apply_config_to_env():
    cfg = merged_config()
    for k, v in cfg.items():
        if str(v).strip():
            os.environ[k] = str(v).strip()

async def monitor_bot_task(task):
    global bot_error, bot_started
    try:
        await task
    except Exception as e:
        bot_error = str(e)
        bot_started = False
        print(f"❌ BOT TASK CRASHED: {e}", flush=True)

async def start_bot_if_ready():
    global bot_task, bot_error, bot_started
    if bot_task and not bot_task.done():
        return True
    if not has_full_config():
        return False
    try:
        apply_config_to_env()
        import bot_app
        bot_task = asyncio.create_task(bot_app.main())
        asyncio.create_task(monitor_bot_task(bot_task))
        bot_started = True
        bot_error = ""
        return True
    except Exception as e:
        bot_error = str(e)
        bot_started = False
        print(f"❌ BOT START ERROR: {e}", flush=True)
        return False

STYLE = """
body{font-family:Tahoma,Arial,sans-serif;background:#0f172a;color:#e5e7eb;margin:0;direction:rtl}
.wrap{max-width:760px;margin:45px auto;padding:24px}
.card{background:#111827;border:1px solid #334155;border-radius:18px;padding:24px;box-shadow:0 20px 60px #0008}
h1{margin-top:0;color:#fff;font-size:26px}.muted{color:#94a3b8;line-height:1.9}
label{display:block;margin:16px 0 6px;color:#cbd5e1}input{width:100%;box-sizing:border-box;padding:13px;border-radius:12px;border:1px solid #475569;background:#020617;color:#fff;font-size:15px;direction:ltr}
button{margin-top:20px;background:#22c55e;color:#06220f;border:0;border-radius:12px;padding:13px 20px;font-weight:bold;cursor:pointer;font-size:16px}
.err{background:#7f1d1d;border:1px solid #ef4444;color:#fee2e2;padding:12px;border-radius:12px;margin:12px 0;direction:ltr;text-align:left}
.ok{background:#064e3b;border:1px solid #10b981;color:#d1fae5;padding:12px;border-radius:12px;margin:12px 0}
code{background:#020617;padding:2px 6px;border-radius:6px;direction:ltr;display:inline-block}.ltr{direction:ltr;text-align:left}
"""

def page(content):
    return web.Response(text=f"""<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Ultra Bot Setup</title><style>{STYLE}</style></head><body><div class='wrap'><div class='card'>{content}</div></div></body></html>""", content_type="text/html")

async def index(request):
    await start_bot_if_ready()
    cfg = merged_config()
    missing = [k for k in REQUIRED if not str(cfg.get(k, "")).strip()]
    if missing:
        error = f"<div class='err'>Missing: {', '.join(missing)}</div>" if missing else ""
        return page(f"""
        <h1>⚙️ راه‌اندازی ربات</h1>
        <p class='muted'>اطلاعات را اینجا وارد کن. بعد از ذخیره، ربات بدون نیاز به Environment Variables اجرا می‌شود.</p>
        {error}
        <form method='post' action='/setup'>
          <label>API_ID</label><input name='API_ID' value='{html.escape(cfg.get('API_ID',''))}' placeholder='15153852' required>
          <label>API_HASH</label><input name='API_HASH' value='{html.escape(cfg.get('API_HASH',''))}' placeholder='your_api_hash' required>
          <label>BOT_TOKEN</label><input name='BOT_TOKEN' value='{html.escape(cfg.get('BOT_TOKEN',''))}' placeholder='123456:ABC...' required>
          <label>OWNER_ID</label><input name='OWNER_ID' value='{html.escape(cfg.get('OWNER_ID',''))}' placeholder='1232259973' required>
          <label>DB_CHANNEL_ID</label><input name='DB_CHANNEL_ID' value='{html.escape(cfg.get('DB_CHANNEL_ID',''))}' placeholder='@channel یا -1001234567890' required>
          <label>SETTINGS_MSG_ID اختیاری</label><input name='SETTINGS_MSG_ID' value='{html.escape(cfg.get('SETTINGS_MSG_ID',''))}' placeholder='مثلا 268 یا لینک پیام تنظیمات'>
          <label>DB_MSG_ID اختیاری</label><input name='DB_MSG_ID' value='{html.escape(cfg.get('DB_MSG_ID',''))}' placeholder='مثلا 3426 یا لینک پیام فایل بکاپ دیتابیس'>
          <button type='submit'>ذخیره و اجرای ربات</button>
        </form>
        <p class='muted'>نکته: ربات باید داخل کانال دیتابیس ادمین باشد.</p>
        """)
    status = "در حال اجرا" if bot_task and not bot_task.done() else "تنظیمات ثبت شده؛ در حال شروع یا متوقف شده"
    err = f"<div class='err'>{html.escape(bot_error)}</div>" if bot_error else ""
    return page(f"""
    <h1>✅ Ultra Premium Bot</h1>
    <div class='ok'>وضعیت: {status}</div>
    {err}
    <p class='muted'>اگر ربات در تلگرام جواب نمی‌دهد، لاگ‌های Deploy را چک کن و مطمئن شو توکن درست است و ربات در کانال دیتابیس ادمین شده.</p>
    <div class='muted ltr'>SETTINGS_MSG_ID: {html.escape(cfg.get('SETTINGS_MSG_ID','') or 'auto')}<br>DB_MSG_ID: {html.escape(cfg.get('DB_MSG_ID','') or 'auto')}</div>
    <p><a style='color:#93c5fd' href='/setup'>ویرایش تنظیمات / وارد کردن آیدی بکاپ</a></p>
    """)

async def setup_get(request):
    cfg = merged_config()
    return page(f"""
    <h1>✏️ ویرایش تنظیمات</h1>
    <form method='post' action='/setup'>
      <label>API_ID</label><input name='API_ID' value='{html.escape(cfg.get('API_ID',''))}' required>
      <label>API_HASH</label><input name='API_HASH' value='{html.escape(cfg.get('API_HASH',''))}' required>
      <label>BOT_TOKEN</label><input name='BOT_TOKEN' value='{html.escape(cfg.get('BOT_TOKEN',''))}' required>
      <label>OWNER_ID</label><input name='OWNER_ID' value='{html.escape(cfg.get('OWNER_ID',''))}' required>
      <label>DB_CHANNEL_ID</label><input name='DB_CHANNEL_ID' value='{html.escape(cfg.get('DB_CHANNEL_ID',''))}' required>
      <label>SETTINGS_MSG_ID اختیاری</label><input name='SETTINGS_MSG_ID' value='{html.escape(cfg.get('SETTINGS_MSG_ID',''))}' placeholder='مثلا 268 یا لینک پیام'>
      <label>DB_MSG_ID اختیاری</label><input name='DB_MSG_ID' value='{html.escape(cfg.get('DB_MSG_ID',''))}' placeholder='مثلا 3426 یا لینک پیام'>
      <button type='submit'>ذخیره</button>
    </form>
    """)

def clean_msg_id(value: str) -> str:
    value = str(value).strip()
    if not value:
        return ""
    if "/" in value:
        value = value.split("/")[-1]
    return value

async def setup_post(request):
    global bot_error, bot_task, bot_started
    data = await request.post()
    cfg = {k: str(data.get(k, "")).strip() for k in REQUIRED + OPTIONAL}
    
    # Extract IDs if user passed full links
    for optional_id in OPTIONAL:
        if cfg.get(optional_id):
            cfg[optional_id] = clean_msg_id(cfg[optional_id])

    # Basic validation
    if not cfg["API_ID"].isdigit():
        return page("<h1>❌ خطا</h1><div class='err'>API_ID باید عدد باشد.</div><p><a style='color:#93c5fd' href='/setup'>بازگشت</a></p>")
    if not cfg["OWNER_ID"].isdigit():
        return page("<h1>❌ خطا</h1><div class='err'>OWNER_ID باید عدد باشد.</div><p><a style='color:#93c5fd' href='/setup'>بازگشت</a></p>")
    for optional_id in OPTIONAL:
        if cfg.get(optional_id) and not cfg[optional_id].isdigit():
            return page(f"<h1>❌ خطا</h1><div class='err'>{optional_id} باید عدد باشد یا خالی بماند.</div><p><a style='color:#93c5fd' href='/setup'>بازگشت</a></p>")
    if not all(cfg[k] for k in REQUIRED):
        return page("<h1>❌ خطا</h1><div class='err'>همه فیلدها باید پر شوند.</div><p><a style='color:#93c5fd' href='/setup'>بازگشت</a></p>")
    save_config_file(cfg)
    apply_config_to_env()
    # If bot was running with old config, restart whole process is safest.
    if bot_started and bot_task and not bot_task.done():
        return page("<h1>✅ ذخیره شد</h1><div class='ok'>تنظیمات ذخیره شد. برای اعمال کامل، از پنل سایت Restart / Redeploy بزن.</div><p><a style='color:#93c5fd' href='/'>وضعیت</a></p>")
    ok = await start_bot_if_ready()
    if ok:
        return page("<h1>✅ ذخیره شد</h1><div class='ok'>ربات شروع به اجرا کرد. حالا در تلگرام /start بزن.</div><p><a style='color:#93c5fd' href='/'>وضعیت</a></p>")
    return page(f"<h1>❌ خطا در شروع ربات</h1><div class='err'>{html.escape(bot_error)}</div><p><a style='color:#93c5fd' href='/setup'>بازگشت</a></p>")

async def health(request):
    return web.json_response({
        "ok": True,
        "configured": has_full_config(),
        "bot_running": bool(bot_task and not bot_task.done()),
        "bot_error": bot_error,
    })

async def on_startup(app):
    await start_bot_if_ready()

def create_app():
    app = web.Application()
    app.router.add_get('/', index)
    app.router.add_get('/setup', setup_get)
    app.router.add_post('/setup', setup_post)
    app.router.add_get('/health', health)
    app.on_startup.append(on_startup)
    return app

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"🌐 Setup/status web server running on port {port}")
    web.run_app(create_app(), host="0.0.0.0", port=port)
