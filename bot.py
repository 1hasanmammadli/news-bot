"""
AI Xəbər Botu — Telegram + Grok (xAI) canlı veb axtarışı ilə
=============================================================

Xüsusiyyətlər:
  - Webhook (Render üçün), secret-token ilə qorunur
  - Link-based access control: yalnız /invite ilə yaradılan tokendən
    keçən istifadəçilər botdan istifadə edə bilər
  - Admin əmrləri: /invite, /users, /revoke
  - Hər 3 saatdan bir (Bakı vaxtı) BÜTÜN kateqoriyalar üzrə ən son
    breaking TOP 3 xəbər bütün icazəli istifadəçilərə göndərilir
  - Grok-un daxili Web Search aləti ilə CANLI internet axtarışı —
    xülasələr ən son (bugünkü/dünənki) hadisələrə əsaslanır
  - Cavablar strukturlaşdırılmış, oxunaqlı formatda (Telegram HTML,
    başlıq + qısa izah + mənbə + vaxt), az sayda emoji ilə
  - Tək event loop (background thread) + Flask webhook inteqrasiyası,
    fork-dan sonra (preload_app aktiv olan mühitlərdə) loop-un özünü
    avtomatik sağaltması ilə
  - Uzun mesajlar Telegram-ın 4096 simvol limitinə görə bölünür

VACİB (Render üçün): Start Command-də mütləq TƏK worker olmalıdır,
əks halda scheduler hər worker-də ayrıca işləyib eyni mesajı bir
neçə dəfə göndərər:

    gunicorn --workers 1 --threads 4 --timeout 120 bot:app

Lazımi mühit dəyişənləri (Render > Environment):
    XAI_API_KEY             - console.x.ai-dan alınan Grok API açarı
    TELEGRAM_BOT_TOKEN      - BotFather-dan alınan token
    TELEGRAM_WEBHOOK_SECRET - özünüz seçdiyiniz təsadüfi uzun sətir
                              (məs: `openssl rand -hex 24` ilə yaradın)
    WEBHOOK_URL             - https://<render-app-adiniz>.onrender.com/telegram
    ADMIN_USER_ID           - sizin Telegram numeric user id-niz
                              (öyrənmək üçün @userinfobot-a yazın)
    DEFAULT_CATEGORY        - (könüllü) artıq yalnız fallback üçün
                              istifadə olunur, default: cat_azerbaijan
    ALLOWED_USERS_FILE      - (könüllü) icazəli istifadəçilərin
                              saxlandığı fayl, default: allowed_users.json
    GROK_MODEL              - (könüllü) istifadə olunacaq Grok modeli,
                              default: grok-4.3

QEYD: Render-in pulsuz planında disk müvəqqətidir (hər yenidən
deploy-da silinir). Əgər icazəli istifadəçi siyahısının deploylar
arasında qalmasını istəyirsinizsə, Render-də "Persistent Disk"
qoşun və ALLOWED_USERS_FILE-i o disk üzərindəki yola göstərin
(məs: /var/data/allowed_users.json), və ya ADMIN_USER_ID-dən başqa
hər dəfə yenidən /invite yaratmağa hazır olun.
"""

import os
import json
import time
import asyncio
import logging
import secrets
import threading
from pathlib import Path
from datetime import datetime, timedelta

import pytz
from flask import Flask, request, abort
from telegram import Bot, Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)
from telegram.error import TelegramError
from xai_sdk import Client as XAIClient
from xai_sdk.chat import user as xai_user
from xai_sdk.tools import web_search
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

# --------------------------------------------------------------------------
# Loqlama
# --------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("news_bot")

# --------------------------------------------------------------------------
# Mühit dəyişənləri və fail-fast yoxlama
# --------------------------------------------------------------------------
XAI_API_KEY = os.environ.get("XAI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL")  # məs: https://xyz.onrender.com/telegram
ADMIN_USER_ID_RAW = os.environ.get("ADMIN_USER_ID")
DEFAULT_CATEGORY = os.environ.get("DEFAULT_CATEGORY", "cat_azerbaijan")
ALLOWED_USERS_FILE = Path(os.environ.get("ALLOWED_USERS_FILE", "allowed_users.json"))
INVITE_TTL_MINUTES = int(os.environ.get("INVITE_TTL_MINUTES", "60"))
GROK_MODEL = os.environ.get("GROK_MODEL", "grok-4.3")

_required = {
    "XAI_API_KEY": XAI_API_KEY,
    "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
    "TELEGRAM_WEBHOOK_SECRET": TELEGRAM_WEBHOOK_SECRET,
    "WEBHOOK_URL": WEBHOOK_URL,
    "ADMIN_USER_ID": ADMIN_USER_ID_RAW,
}
_missing = [name for name, val in _required.items() if not val]
if _missing:
    raise RuntimeError(
        f"Aşağıdakı mühit dəyişənləri təyin edilməyib: {', '.join(_missing)}. "
        "Render > Environment bölməsindən əlavə edin."
    )

try:
    ADMIN_USER_ID = int(ADMIN_USER_ID_RAW)
except ValueError:
    raise RuntimeError("ADMIN_USER_ID rəqəm olmalıdır (Telegram numeric user id).")

# --------------------------------------------------------------------------
# Kateqoriyalar
# --------------------------------------------------------------------------
CATEGORIES = {
    "cat_azerbaijan": {
        "name": "🇦🇿 Azərbaycan",
        "domains": (
            "report.az, trend.az, apa.az, azertag.az, azernews.az, caliber.az, "
            "president.az, mfa.gov.az, oxu.az, qafqazinfo.az, baku.ws, milli.az, "
            "haqqin.az, bizim.media, teleqraf.com, yenisabah.az, musavat.com, "
            "axar.az, 1news.az, demokrat.az, moderator.az, publika.az, lent.az, "
            "day.az, kulis.az, yeniavaz.com, news24.az, toplum.tv"
        ),
    },
    "cat_world": {
        "name": "🌐 Dünya",
        "domains": "reuters.com, apnews.com, bbc.com, aljazeera.com, cnn.com, theguardian.com, dw.com, france24.com",
    },
    "cat_tech": {
        "name": "💻 Texnologiya",
        "domains": "techcrunch.com, theverge.com, wired.com, engadget.com, arstechnica.com, zdnet.com",
    },
    "cat_ai": {
        "name": "🤖 Süni İntellekt",
        "domains": "theverge.com, techcrunch.com, wired.com, venturebeat.com, openai.com, deepmind.google",
    },
    "cat_business": {
        "name": "📊 Biznes və Maliyyə",
        "domains": "bloomberg.com, ft.com, wsj.com, cnbc.com, forbes.com, finance.yahoo.com",
    },
    "cat_science": {
        "name": "🔬 Elm və Təbiət",
        "domains": "nature.com, sciencemag.org, sciencedaily.com, newscientist.com, nasa.gov",
    },
    "cat_sports": {
        "name": "⚽ İdman",
        "domains": "espn.com, bbc.com/sport, cbssports.com, skysports.com, uefa.com, fifa.com",
    },
    "cat_crypto": {
        "name": "🪙 Kriptovalyuta",
        "domains": "coindesk.com, cointelegraph.com, decrypt.co, theblock.co",
    },
}

if DEFAULT_CATEGORY not in CATEGORIES:
    logger.warning(
        "DEFAULT_CATEGORY (%s) tanınmır, 'cat_azerbaijan' istifadə olunacaq.",
        DEFAULT_CATEGORY,
    )
    DEFAULT_CATEGORY = "cat_azerbaijan"

TELEGRAM_MAX_LEN = 4096
SCHEDULED_TOP_N = 3  # hər kateqoriya üçün planlaşdırılmış göndərişdə neçə breaking xəbər

# --------------------------------------------------------------------------
# İcazəli istifadəçilər (link-based access) — JSON fayl üzərində saxlanılır
# --------------------------------------------------------------------------
_allowed_lock = threading.Lock()


def _load_allowed_users() -> set:
    if ALLOWED_USERS_FILE.exists():
        try:
            data = json.loads(ALLOWED_USERS_FILE.read_text(encoding="utf-8"))
            return set(int(uid) for uid in data)
        except (json.JSONDecodeError, ValueError, OSError) as exc:
            logger.error("allowed_users faylı oxunmadı (%s), boş siyahı ilə başlanılır.", exc)
    return set()


def _save_allowed_users(users: set) -> None:
    try:
        ALLOWED_USERS_FILE.write_text(
            json.dumps(sorted(users)), encoding="utf-8"
        )
    except OSError as exc:
        logger.error("allowed_users faylına yazıla bilmədi: %s", exc)


_allowed_users = _load_allowed_users()

# Aktiv (istifadə olunmamış) invite token-lər: token -> vaxt bitmə anı (UTC)
_pending_invites: dict[str, datetime] = {}
_invites_lock = threading.Lock()


def is_allowed(user_id: int) -> bool:
    if user_id == ADMIN_USER_ID:
        return True
    with _allowed_lock:
        return user_id in _allowed_users


def grant_access(user_id: int) -> None:
    with _allowed_lock:
        _allowed_users.add(user_id)
        _save_allowed_users(_allowed_users)


def revoke_access(user_id: int) -> bool:
    with _allowed_lock:
        if user_id in _allowed_users:
            _allowed_users.discard(user_id)
            _save_allowed_users(_allowed_users)
            return True
        return False


def create_invite_token() -> str:
    token = secrets.token_urlsafe(16)
    expires_at = datetime.utcnow() + timedelta(minutes=INVITE_TTL_MINUTES)
    with _invites_lock:
        _pending_invites[token] = expires_at
    return token


def consume_invite_token(token: str) -> bool:
    with _invites_lock:
        expires_at = _pending_invites.get(token)
        if expires_at is None:
            return False
        if datetime.utcnow() > expires_at:
            del _pending_invites[token]
            return False
        del _pending_invites[token]
        return True


# --------------------------------------------------------------------------
# Grok (xAI) ilə xəbər xülasəsi — canlı Web Search aləti ilə
# --------------------------------------------------------------------------
_xai_client = XAIClient(api_key=XAI_API_KEY)


def _build_news_prompt(cat_name: str, domains: str, top_n: int | None) -> str:
    """Grok üçün strukturlaşdırılmış, Telegram HTML-ə uyğun format tələb edən prompt qurur."""
    if top_n:
        count_instr = (
            f"Yalnız ən son, HƏQİQƏTƏN breaking (təzə) statuslu TOP {top_n} xəbəri seç. "
            f"Əgər {top_n}-dan az əhəmiyyətli breaking xəbər tapa bilmirsənsə, yalnız "
            "tapdığın qədərini ver, boş yer üçün uydurma xəbər yazma."
        )
    else:
        count_instr = "Ən vacib bir neçə (təxminən 4-8 arası) son xəbəri seç."

    return (
        f"Sən peşəkar xəbər analitikisən. Veb axtarışı aləti vasitəsilə "
        f"'{cat_name}' kateqoriyası üzrə son 24-48 saatın ən vacib xəbərlərini tap.\n\n"
        f"{count_instr}\n\n"
        f"Xüsusilə bu mənbələrə fokuslan (mümkün olduqda, amma məhdud deyil): {domains}.\n\n"
        "HƏR XƏBƏR ÜÇÜN DƏQİQ AŞAĞIDAKI FORMATDAN İSTİFADƏ ET (bu, Telegram HTML "
        "formatlamasıdır — yalnız <b> və <i> teqlərindən istifadə et, **, ##, - kimi "
        "markdown işarələri İŞLƏTMƏ):\n\n"
        "🔹 <b>Xəbərin qısa və konkret başlığı</b>\n"
        "Xəbərin 1-2 cümləlik izahı, sadə və aydın Azərbaycan dilində.\n"
        "📰 <i>Mənbə: sayt-adı.az</i>  •  🕓 <i>təxmini vaxt (məs: 2 saat əvvəl / bu gün / dünən)</i>\n"
        "\n"
        "Xəbərlər arasında mütləq bir boş sətir qoy ki, vizual olaraq aydın ayrılsınlar. "
        "Mətn daxilində & < > simvolları keçirsə, onları HTML-ə uyğun escape et "
        "(&amp; &lt; &gt;), əks halda mesaj göndərilməyəcək. Uydurma xəbər, tarix və ya "
        "rəqəm yazma — əmin olmadığın məlumatı ehtiyatla, ümumi şəkildə ifadə et."
    )


def _fetch_news_summary_sync(category_key: str, top_n: int | None = None) -> str | None:
    """Sinxron Grok çağırışı. Yalnız asyncio.to_thread() vasitəsilə çağırılmalıdır."""
    cat_info = CATEGORIES.get(category_key, CATEGORIES["cat_world"])
    cat_name = cat_info["name"]
    domains = cat_info["domains"]
    prompt = _build_news_prompt(cat_name, domains, top_n)

    try:
        chat = _xai_client.chat.create(
            model=GROK_MODEL,
            tools=[web_search()],
        )
        chat.append(xai_user(prompt))
        response = chat.sample()
        return response.content
    except Exception:
        logger.exception("Grok API xətası (kateqoriya=%s)", category_key)
        return None


async def get_news_summary_by_category(category_key: str, top_n: int | None = None) -> str | None:
    """Sinxron Grok çağırışını ayrı thread-də işə salır ki, event loop bloklanmasın."""
    return await asyncio.to_thread(_fetch_news_summary_sync, category_key, top_n)


def split_message(text: str, limit: int = TELEGRAM_MAX_LEN) -> list[str]:
    """Telegram-ın 4096 simvol limitinə görə mesajı sətir sərhədlərindən bölür."""
    if len(text) <= limit:
        return [text]

    chunks = []
    current = ""
    for line in text.split("\n"):
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            if current:
                chunks.append(current)
            # Tək sətir özü limitdən uzundursa, məcburi kəsirik
            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


# --------------------------------------------------------------------------
# Telegram-a təhlükəsiz göndəriş — HTML parse xətası olsa, plain mətnə keçir
# --------------------------------------------------------------------------
async def _safe_edit_message(query, text: str, reply_markup=None) -> None:
    try:
        await query.edit_message_text(
            text,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except TelegramError:
        logger.warning("HTML formatı ilə edit uğursuz oldu, plain mətnlə cəhd edilir.")
        try:
            await query.edit_message_text(
                text, reply_markup=reply_markup, disable_web_page_preview=True
            )
        except TelegramError:
            logger.exception("Mesaj edit edilə bilmədi (chat_id=%s)", query.message.chat_id)


async def _safe_send_message(bot, chat_id, text: str) -> None:
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except TelegramError:
        logger.warning("HTML formatı ilə göndəriş uğursuz oldu (chat_id=%s), plain mətnlə cəhd edilir.", chat_id)
        await bot.send_message(chat_id=chat_id, text=text, disable_web_page_preview=True)


# --------------------------------------------------------------------------
# Klaviatura
# --------------------------------------------------------------------------
def get_main_keyboard() -> InlineKeyboardMarkup:
    keyboard = []
    keys = list(CATEGORIES.keys())
    for i in range(0, len(keys), 2):
        row = [InlineKeyboardButton(CATEGORIES[keys[i]]["name"], callback_data=keys[i])]
        if i + 1 < len(keys):
            row.append(InlineKeyboardButton(CATEGORIES[keys[i + 1]]["name"], callback_data=keys[i + 1]))
        keyboard.append(row)
    return InlineKeyboardMarkup(keyboard)


# --------------------------------------------------------------------------
# Telegram handler-ləri
# --------------------------------------------------------------------------
ACCESS_DENIED_TEXT = (
    "🚫 Bu bot yalnız dəvət linki ilə istifadə oluna bilər.\n"
    "Zəhmət olmasa botu sizə göndərən şəxsdən dəvət linki istəyin."
)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info("start_command çağırıldı (user_id=%s, args=%s)", user_id, context.args)

    if not is_allowed(user_id):
        # Deep-link vasitəsilə invite token gəlibmi? (t.me/BotAdi?start=TOKEN)
        token = context.args[0] if context.args else None
        if token and consume_invite_token(token):
            grant_access(user_id)
            logger.info("Yeni istifadəçiyə icazə verildi: %s", user_id)
        else:
            await update.message.reply_text(ACCESS_DENIED_TEXT)
            return

    welcome_text = (
        "Salam! 🤖 Mən sizin fərdiləşdirilmiş AI Xəbər Botunuzam.\n\n"
        "Aşağıdakı kateqoriyalardan birini seçərək həmin sahə üzrə ən son dünya "
        "və yerli xəbərləri əldə edə bilərsiniz:"
    )
    await update.message.reply_text(welcome_text, reply_markup=get_main_keyboard())


async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id

    if not is_allowed(user_id):
        await query.answer("Giriş icazəniz yoxdur.", show_alert=True)
        return

    await query.answer()
    cat_name = CATEGORIES.get(query.data, {"name": "Xəbər"})["name"]

    try:
        await query.edit_message_text(f"⏳ '{cat_name}' kateqoriyası üzrə ən son xəbər axtarılır...")
    except TelegramError:
        pass  # eyni mətnə edit etməyə çalışsa Telegram xəta verə bilər, əhəmiyyətsizdir

    summary = await get_news_summary_by_category(query.data)
    text = summary if summary else "⚠️ Xəbərləri almaq mümkün olmadı, bir az sonra yenidən cəhd edin."

    chunks = split_message(text)
    await _safe_edit_message(query, chunks[0], reply_markup=get_main_keyboard())
    for extra in chunks[1:]:
        await _safe_send_message(context.bot, query.message.chat_id, extra)


async def invite_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_USER_ID:
        return  # sükutla yox say — botun admin əmrlərinin varlığını sızdırmırıq

    token = create_invite_token()
    bot_username = context.bot_data.get("bot_username")
    link = f"https://t.me/{bot_username}?start={token}"
    await update.message.reply_text(
        f"✅ Dəvət linki yaradıldı ({INVITE_TTL_MINUTES} dəqiqə etibarlıdır, tək istifadəlikdir):\n{link}"
    )


async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_USER_ID:
        return
    with _allowed_lock:
        users = sorted(_allowed_users)
    text = "İcazəli istifadəçilər:\n" + ("\n".join(str(u) for u in users) if users else "(heç kim yoxdur)")
    await update.message.reply_text(text)


async def revoke_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_USER_ID:
        return
    if not context.args:
        await update.message.reply_text("İstifadə: /revoke <user_id>")
        return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("user_id rəqəm olmalıdır.")
        return
    if revoke_access(target_id):
        await update.message.reply_text(f"🗑️ İstifadəçi {target_id} üçün icazə ləğv edildi.")
    else:
        await update.message.reply_text("Bu ID icazəli istifadəçilər arasında tapılmadı.")


async def error_handler(update, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Update emalı zamanı xəta: %s", context.error, exc_info=context.error)


async def process_update_safe(update: Update):
    """process_update-i loglama ilə əhatələyir ki, heç nə səssizcə itməsin."""
    logger.info("Update emalı BAŞLADI (update_id=%s)", update.update_id)
    try:
        await tg_app.process_update(update)
    except Exception:
        logger.exception("process_update daxilində tutulmamış xəta (update_id=%s)", update.update_id)
    else:
        logger.info("Update emalı BİTDİ (update_id=%s)", update.update_id)


# --------------------------------------------------------------------------
# Application qurulması
# --------------------------------------------------------------------------
tg_app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
tg_app.add_handler(CommandHandler("start", start_command))
tg_app.add_handler(CommandHandler("invite", invite_command))
tg_app.add_handler(CommandHandler("users", users_command))
tg_app.add_handler(CommandHandler("revoke", revoke_command))
tg_app.add_handler(CallbackQueryHandler(button_click))
tg_app.add_error_handler(error_handler)

# --------------------------------------------------------------------------
# Tək, daimi event loop (background thread) — bütün async əməliyyatlar buradan keçir
#
# QEYD: Bəzi mühitlərdə (Render daxil) gunicorn preload_app rejimi ilə işə
# düşə bilər (açıq şəkildə Start Command-də göstərilməsə belə). Bu halda
# modul master prosesdə import olunur, background thread orada başlayır,
# sonra worker fork olunanda həmin thread uşaq prosesə keçmir (fork yalnız
# fork edən thread-i kopyalayır). Nəticədə _loop "running" görünsə də,
# faktiki icra edən thread ölü olur və tapşırıqlar sonsuza qədər gözləyir.
#
# Bunun qarşısını almaq üçün _ensure_loop_running() hər çağırışdan əvvəl
# loop-un HƏQİQƏTƏN canlı olduğunu yoxlayır və lazım gələrsə onu (və
# _startup() nəticəsində qurulan webhook/bot_username kimi vəziyyəti)
# həmin prosesdə yenidən qurur.
# --------------------------------------------------------------------------
_loop = asyncio.new_event_loop()
_loop_thread: threading.Thread | None = None
_loop_setup_lock = threading.Lock()


def _loop_exception_handler(loop, context):
    logger.error("Asyncio loop-un öz exception handler-i: %s", context)


def _run_loop_forever():
    asyncio.set_event_loop(_loop)
    _loop.set_exception_handler(_loop_exception_handler)
    logger.info(
        "Background event loop thread BAŞLADI (thread=%s, pid=%s)",
        threading.get_ident(), os.getpid(),
    )
    try:
        _loop.run_forever()
    except BaseException:
        logger.exception("Background event loop run_forever() İSTİSNA İLƏ DAYANDI!")
    finally:
        logger.error("Background event loop run_forever() SONA ÇATDI (pid=%s)", os.getpid())


async def _startup():
    await tg_app.initialize()
    me = await tg_app.bot.get_me()
    tg_app.bot_data["bot_username"] = me.username
    await tg_app.bot.set_webhook(url=WEBHOOK_URL, secret_token=TELEGRAM_WEBHOOK_SECRET)
    logger.info("Webhook quruldu: %s (bot: @%s)", WEBHOOK_URL, me.username)


def _ensure_loop_running():
    """Loop thread ölü/yoxdursa (məs. fork-dan sonra) onu təzədən qurub _startup-u işə salır."""
    global _loop, _loop_thread

    if _loop_thread is not None and _loop_thread.is_alive() and _loop.is_running():
        return

    with _loop_setup_lock:
        # Lock alındıqdan sonra bir də yoxlayaq (başqa thread artıq düzəldib ola bilər)
        if _loop_thread is not None and _loop_thread.is_alive() and _loop.is_running():
            return

        logger.warning(
            "Loop thread aktiv deyil (pid=%s, mövcud_thread=%s) — YENİDƏN QURULUR...",
            os.getpid(), _loop_thread,
        )

        _loop = asyncio.new_event_loop()
        _loop_thread = threading.Thread(target=_run_loop_forever, daemon=True, name="bot-event-loop")
        _loop_thread.start()

        # loop-un run_forever()-ə çatmasını qısa gözləyək
        for _ in range(100):
            if _loop.is_running():
                break
            time.sleep(0.05)

        fut = asyncio.run_coroutine_threadsafe(_startup(), _loop)
        fut.result(timeout=30)
        logger.info("Loop yenidən quruldu və _startup() uğurla bitdi (pid=%s)", os.getpid())


def run_coro(coro, timeout: float | None = None):
    """Background loop-da bir coroutine işə salır. timeout verilsə nəticəni gözləyir."""
    _ensure_loop_running()
    future = asyncio.run_coroutine_threadsafe(coro, _loop)
    if timeout is not None:
        return future.result(timeout=timeout)
    return future


# Modul import olunanda loop-u dərhal qur (normal, fork olmayan halda bu kifayətdir)
_ensure_loop_running()

# --------------------------------------------------------------------------
# Scheduler — hər 3 saatdan bir (Bakı vaxtı) BÜTÜN kateqoriyalar üzrə
# breaking TOP 3 xəbəri bütün icazəli istifadəçilərə göndərir
# --------------------------------------------------------------------------
baku_tz = pytz.timezone("Asia/Baku")


async def _broadcast_scheduled_news():
    # Bütün kateqoriyalar üçün eyni anda (paralel) sorğu göndəririk ki,
    # 8 ardıcıl Grok çağırışı əvəzinə ümumi gözləmə vaxtı qısa olsun.
    category_keys = list(CATEGORIES.keys())
    results = await asyncio.gather(
        *[get_news_summary_by_category(key, top_n=SCHEDULED_TOP_N) for key in category_keys],
        return_exceptions=True,
    )

    sections = []
    for cat_key, result in zip(category_keys, results):
        if isinstance(result, Exception) or not result:
            logger.warning("Planlaşdırılmış xülasə: '%s' kateqoriyası üçün nəticə alınmadı.", cat_key)
            continue
        cat_name = CATEGORIES[cat_key]["name"]
        sections.append(f"<b>{cat_name}</b>\n\n{result}")

    if not sections:
        logger.warning("Heç bir kateqoriya üçün xülasə alınmadı, göndəriş tamamilə atlanıldı.")
        return

    now_str = datetime.now(baku_tz).strftime("%d.%m.%Y, %H:%M")
    header = f"🕒 <b>Planlaşdırılmış xəbər xülasəsi</b> — {now_str} (Bakı vaxtı)\n"
    separator = "\n➖➖➖➖➖➖➖➖➖➖\n\n"
    full_text = header + "\n" + separator.join(sections)

    chunks = split_message(full_text)
    with _allowed_lock:
        recipients = set(_allowed_users) | {ADMIN_USER_ID}

    for chat_id in recipients:
        try:
            for chunk in chunks:
                await _safe_send_message(tg_app.bot, chat_id, chunk)
        except TelegramError:
            logger.exception("Planlaşdırılmış mesaj göndərilmədi (chat_id=%s)", chat_id)


def scheduled_job():
    try:
        # 8 kateqoriya paralel sorğulandığı üçün timeout-u bir qədər geniş saxlayırıq
        run_coro(_broadcast_scheduled_news(), timeout=280)
    except Exception:
        logger.exception("Planlaşdırılmış tapşırıq icra edilərkən xəta baş verdi.")


# --------------------------------------------------------------------------
# MÜVƏQQƏTİ OLARAQ SÖNDÜRÜLÜB: manual test mərhələsindəyik (yalnız düymə
# klikləri ilə sorğu göndərilir, usage izlənilir). Lazım olanda aşağıdakı
# 3 sətri commentdən çıxar ki, hər 3 saatdan bir avtomatik göndəriş yenidən
# aktivləşsin.
# --------------------------------------------------------------------------
scheduler = BackgroundScheduler(daemon=True, timezone=baku_tz)
# scheduler.add_job(
#     scheduled_job,
#     trigger=CronTrigger(hour="0,3,6,9,12,15,18,21", minute=0, timezone=baku_tz),
#     id="broadcast_news_every_3h",
#     replace_existing=True,
# )
# scheduler.start()

# --------------------------------------------------------------------------
# Flask
# --------------------------------------------------------------------------
app = Flask(__name__)


@app.route("/")
def home():
    return "Bot və Kateqoriya sistemi aktivdir!", 200


@app.route("/telegram", methods=["POST"])
def telegram_webhook():
    secret_header = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if secret_header != TELEGRAM_WEBHOOK_SECRET:
        logger.warning("Yanlış webhook secret token ilə sorğu gəldi (IP: %s)", request.remote_addr)
        abort(403)

    try:
        update_json = request.get_json(force=True)
    except Exception:
        logger.warning("Webhook-a yanlış formatlı JSON göndərildi.")
        return "Bad Request", 400

    update = Update.de_json(update_json, tg_app.bot)

    # Hər sorğudan əvvəl loop-un HƏQİQƏTƏN canlı olduğunu təsdiqləyirik.
    # Fork-dan sonra thread ölü olsa belə, bu, onu avtomatik yenidən qurur.
    _ensure_loop_running()

    logger.info(
        "Webhook-dan update qəbul edildi (update_id=%s, loop_thread_alive=%s, loop_running=%s, pid=%s)",
        update.update_id,
        _loop_thread.is_alive() if _loop_thread else None,
        _loop.is_running(),
        os.getpid(),
    )

    future = asyncio.run_coroutine_threadsafe(process_update_safe(update), _loop)

    def _log_exception(fut):
        try:
            exc = fut.exception()
        except Exception as callback_exc:
            logger.error("Future nəticəsi oxunarkən xəta: %s", callback_exc)
            return
        if exc:
            logger.error("Update emalı zamanı gözlənilməyən xəta: %s", exc, exc_info=exc)

    future.add_done_callback(_log_exception)

    return "OK", 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
