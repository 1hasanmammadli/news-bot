import os
import asyncio
import logging
import pytz
from flask import Flask
from telegram import Bot
from google import genai
from apscheduler.schedulers.background import BackgroundScheduler

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

def get_news_summary():
    if not GEMINI_API_KEY:
        logging.error("GEMINI_API_KEY təyin edilməyib!")
        return None
    try:
        ai_client = genai.Client(api_key=GEMINI_API_KEY)
        chat = ai_client.chats.create(model="gemini-3.6-flash")
        response = chat.send_message(
            "Son saatlarda baş verən mühüm dunya və texnologiya xəbərlərini tap və Azərbaycan dilində qısa, aydın bəndlər şəklində xülasə et."
        )
        return response.text
    except Exception as e:
        logging.error(f"Gemini API xətası: {e}")
        return None

async def send_telegram_message(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logging.error("Telegram konfiqurasiyası əskikdir!")
        return
    tg_bot = Bot(token=TELEGRAM_BOT_TOKEN)
    async with tg_bot:
        await tg_bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=text)

def process_and_send():
    print("Avtomatik xəbər tapşırığı işə düşdü...")
    summary = get_news_summary()
    
    if summary:
        asyncio.run(send_telegram_message(summary))
        print("Xəbər Telegram-a göndərildi.")
    else:
        error_msg = "Təəssüf ki, AI servisləri müvəqqəti məşğul olduğu üçün xəbərlər emal edilə bilmədi."
        asyncio.run(send_telegram_message(error_msg))
        print("Xəta mesajı göndərildi.")

# Bakı saat qurşağının təyini
baku_tz = pytz.timezone('Asia/Baku')

# Taymerin qurulması (Bakı saatı ilə 00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00, 21:00)
scheduler = BackgroundScheduler(daemon=True)
scheduler.add_job(process_and_send, 'cron', hour='0,3,6,9,12,15,18,21', minute=0, timezone=baku_tz)
scheduler.start()

@app.route('/')
def home():
    return "Bot aktivdir və taymer işləyir!"

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
