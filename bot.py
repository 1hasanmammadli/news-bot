import os
import asyncio
import logging
import pytz
from flask import Flask, request
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from google import genai
from apscheduler.schedulers.background import BackgroundScheduler

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# Telegram Application quraşdırılması
tg_app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

# Qlobal Event Loop-u əvvəlcədən yaradırıq və saxlayırıq
bot_loop = asyncio.new_event_loop()

CATEGORIES = {
    "cat_azerbaijan": {
        "name": "🇦🇿 Azərbaycan",
        "domains": "report.az, trend.az, apa.az, azertag.az, azernews.az, caliber.az, president.az, mfa.gov.az"
    },
    "cat_world": {
        "name": "🌐 Dünya",
        "domains": "reuters.com, apnews.com, bcc.com, aljazeera.com, cnn.com, theguardian.com, dw.com, france24.com"
    },
    "cat_tech": {
        "name": "💻 Texnologiya",
        "domains": "techcrunch.com, theverge.com, wired.com, engadget.com, arstechnica.com, zdnet.com"
    },
    "cat_ai": {
        "name": "🤖 Süni İntellekt",
        "domains": "theverge.com, techcrunch.com, wired.com, venturebeat.com, openai.com, deepmind.google"
    },
    "cat_business": {
        "name": "📊 Biznes və Maliyyə",
        "domains": "bloomberg.com, ft.com, wsj.com, cnbc.com, forbes.com, finance.yahoo.com"
    },
    "cat_science": {
        "name": "🔬 Elm və Təbiət",
        "domains": "nature.com, sciencemag.org, sciencedaily.com, newscientist.com, nasa.gov"
    },
    "cat_sports": {
        "name": "⚽ İdman",
        "domains": "espn.com, bcc.com/sport, cbssports.com, skysports.com, uefa.com, fifa.com"
    },
    "cat_crypto": {
        "name": "🪙 Kriptovalyuta",
        "domains": "coindesk.com, cointelegraph.com, decrypt.co, theblock.co"
    }
}

def get_news_summary_by_category(category_key):
    if not GEMINI_API_KEY:
        logging.error("GEMINI_API_KEY təyin edilməyib!")
        return None
     
    cat_info = CATEGORIES.get(category_key, CATEGORIES["cat_world"])
    cat_name = cat_info["name"]
    domains = cat_info["domains"]

    prompt = (
        f"Son saatlarda baş verən ən son və aktual xəbərləri tap. "
        f"Axtarışı edərkən xüsusilə bu mənbələrə üstünlük ver: {domains}.\n\n"
        f"Seçilmiş kateqoriya: {cat_name}\n"
        "Xəbərləri Azərbaycan dilində qısa, aydın bəndlər şəklində xülasə et "
        "və hər xəbərin sonuna istifadə etdiyin orijinal mənbənin adını və linkini əlavə et."
    )

    try:
        ai_client = genai.Client(api_key=GEMINI_API_KEY)
        response = ai_client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config={
                'tools': [{'google_search': {}}]
            }
        )
        return response.text
    except Exception as e:
        logging.error(f"Gemini API xətası: {e}")
        return None

def get_main_keyboard():
    keyboard = []
    keys = list(CATEGORIES.keys())
    for i in range(0, len(keys), 2):
        row = [InlineKeyboardButton(CATEGORIES[keys[i]]["name"], callback_data=keys[i])]
        if i + 1 < len(keys):
            row.append(InlineKeyboardButton(CATEGORIES[keys[i+1]]["name"], callback_data=keys[i+1]))
        keyboard.append(row)
    return InlineKeyboardMarkup(keyboard)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_text = (
        "Salam! 🤖 Mən sizin fərdiləşdirilmiş AI Xəbər Botunuzam.\n\n"
        "Aşağıdakı kateqoriyalardan birini seçərək həmin sahə üzrə ən son dünya və yerli xəbərləri əldə edə bilərsiniz:"
    )
    await update.message.reply_text(welcome_text, reply_markup=get_main_keyboard())

async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    cat_name = CATEGORIES.get(query.data, {"name": "Xəbər"})["name"]
    await query.edit_message_text(f"⏳ '{cat_name}' kateqoriyası üzrə ən son xəbərlər axtarılır...")
    
    summary = get_news_summary_by_category(query.data)
    text = summary if summary else "Xəbərləri almaq mümkün olmadı."
    
    await query.edit_message_text(text, reply_markup=get_main_keyboard(), disable_web_page_preview=True)

tg_app.add_handler(CommandHandler("start", start_command))
tg_app.add_handler(CallbackQueryHandler(button_click))

# Botu işə salmaq üçün async funksiya
async def post_init():
    await tg_app.initialize()
    await tg_app.start()

asyncio.set_event_loop(bot_loop)
bot_loop.run_until_complete(post_init())

baku_tz = pytz.timezone('Asia/Baku')
scheduler = BackgroundScheduler(daemon=True)
scheduler.start()

@app.route('/')
def home():
    return "Bot və Kateqoriya sistemi aktivdir!"

@app.route('/telegram', methods=['POST'])
def telegram_webhook():
    update_json = request.get_json(force=True)
    update = Update.de_json(update_json, tg_app.bot)
    
    # Gələn update-i qlobal loop vasitəsilə təhlükəsiz şəkildə işlədirik
    future = asyncio.run_coroutine_threadsafe(tg_app.process_update(update), bot_loop)
    try:
        future.result(timeout=25) # 25 saniyə gözləyirik
    except Exception as e:
        logging.error(f"Update işlənərkən xəta baş verdi: {e}")
    
    return "OK", 200

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
