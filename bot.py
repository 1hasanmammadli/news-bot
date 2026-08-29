import os
import asyncio
import logging
import pytz
from flask import Flask, request
from telegram import Bot, Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from google import genai
from apscheduler.schedulers.background import BackgroundScheduler

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# Telegram Application quraşdırılması
tg_app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

# 1 və 3-cü problemin həlli: Düzgün model adı və Google Search Grounding aləti
def get_news_summary(prompt="Son saatlarda baş verən mühüm dunya və texnologiya xəbərlərini tap və Azərbaycan dilində qısa, aydın bəndlər şəklində xülasə et."):
    if not GEMINI_API_KEY:
        logging.error("GEMINI_API_KEY təyin edilməyib!")
        return None
    try:
        ai_client = genai.Client(api_key=GEMINI_API_KEY)
        # Model kimi gemini-2.5-flash və canlı internet axtarışı üçün tools əlavə edildi
        response = ai_client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config={
                "tools": [{"google_search": {}}]
            }
        )
        return response.text
    except Exception as e:
        logging.error(f"Gemini API xətası: {e}")
        return None

# Avtomatik göndəriş funksiyası (Sinxron bot göndərişi)
def process_and_send_scheduled():
    print("Avtomatik xəbər tapşırığı işə düşdü...")
    summary = get_news_summary()
    if summary and TELEGRAM_CHAT_ID:
        try:
            bot = Bot(token=TELEGRAM_BOT_TOKEN)
            # 4-cü problemin həlli: Event loop kilitlənməsinin qarşısını almaq üçün safe asyncio istifadəsi
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=summary))
            loop.close()
            print("Xəbər Telegram-a göndərildi.")
        except Exception as e:
            logging.error(f"Telegram göndəriş xətası: {e}")

# Düymə menyusu
def get_main_keyboard():
    keyboard = [
        [InlineKeyboardButton("📰 Ən Son Xəbərlər", callback_data="cat_general")],
        [
            InlineKeyboardButton("💻 Texnologiya", callback_data="cat_tech"),
            InlineKeyboardButton("🤖 Süni İntellekt", callback_data="cat_ai"),
        ],
        [
            InlineKeyboardButton("🌐 Dünya", callback_data="cat_world"),
            InlineKeyboardButton("📈 İqtisadiyyat", callback_data="cat_eco"),
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

# Telegram Komandaları
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_text = (
        "Salam! 🤖 Mən sizin AI Xəbər Botunuzam.\n\n"
        "Hər 3 saatdan bir avtomatik xəbərləri paylaşıram. "
        "İstədiyiniz an aşağıdakı düymələrdən və ya `/xeber` əmrindən istifadə edərək xəbər ala bilərsiniz:"
    )
    await update.message.reply_text(welcome_text, reply_markup=get_main_keyboard())

async def xeber_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ Ən son xəbərlər canlı internetdən gətirilir...")
    summary = get_news_summary()
    text = summary if summary else "Xəbərləri almaq mümkün olmadı."
    await msg.edit_text(text, reply_markup=get_main_keyboard())

# Düymə kliklərinə cavab verən funksiya
async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    prompts = {
        "cat_general": "Son saatlarda baş verən mühüm dunya və texnologiya xəbərlərini tap və Azərbaycan dilində qısa bəndlərlə xülasə et.",
        "cat_tech": "Son günlərin ən vacib texnologiya və qadcet xəbərlərini tap və Azərbaycan dilində qısa bəndlərlə xülasə et.",
        "cat_ai": "Süni İntellekt (AI) sahəsindəki son yenilikləri və xəbərləri tap və Azərbaycan dilində qısa bəndlərlə xülasə et.",
        "cat_world": "Dünyada baş verən son mühüm siyasət və cəmiyyət xəbərlərini tap və Azərbaycan dilində qısa bəndlərlə xülasə et.",
        "cat_eco": "Maliyyə, kriptovalyuta və iqtisadiyyat sahəsindəki son mühüm xəbərləri tap və Azərbaycan dilində qısa bəndlərlə xülasə et."
    }

    selected_prompt = prompts.get(query.data, prompts["cat_general"])
    await query.edit_message_text("⏳ Seçilmiş kateqoriya üzrə canlı axtarış aparılır...")
    
    summary = get_news_summary(selected_prompt)
    text = summary if summary else "Xəbərləri almaq mümkün olmadı."
    await query.edit_message_text(text, reply_markup=get_main_keyboard())

# Handlers
tg_app.add_handler(CommandHandler("start", start_command))
tg_app.add_handler(CommandHandler("xeber", xeber_command))
tg_app.add_handler(MessageHandler(filters.Regex(r'^/xəbər$'), xeber_command))
tg_app.add_handler(CallbackQueryHandler(button_click))

# Bakı saat qurşağının təyini və Scheduler
baku_tz = pytz.timezone('Asia/Baku')
scheduler = BackgroundScheduler(daemon=True)
scheduler.add_job(process_and_send_scheduled, 'cron', hour='0,3,6,9,12,15,18,21', minute=0, timezone=baku_tz)
scheduler.start()

@app.route('/')
def home():
    return "Bot və Webhook aktivdir!"

# 2-ci problemin həlli: Webhook update-lərinin Event Loop kilitlənməsi olmadan emalı
@app.route('/telegram', methods=['POST'])
def telegram_webhook():
    update_json = request.get_json(force=True)
    update = Update.de_json(update_json, tg_app.bot)
    
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(tg_app.process_update(update))
    loop.close()
    
    return "OK", 200

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
