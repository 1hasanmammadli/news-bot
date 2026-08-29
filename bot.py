import os
import asyncio
import logging
from flask import Flask
from telegram import Bot
from google import genai
from google.genai import types

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

ai_client = genai.Client(api_key=GEMINI_API_KEY)
tg_bot = Bot(token=TELEGRAM_BOT_TOKEN)

def get_news_summary():
    try:
        response = ai_client.models.generate_content(
            model="gemini-2.5-flash",
            contents="Bugünkü mühüm dünya və texnologiya xəbərlərini tap və Azərbaycan dilində qısa, aydın bəndlər şəklində xülasə et."
        )
        return response.text
    except Exception as e:
        logging.error(f"Gemini API xətası: {e}")
        return None

async def send_telegram_message(text):
    async with tg_bot:
        await tg_bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=text)

def process_and_send():
    print("Xəbərlər gətirilir...")
    summary = get_news_summary()
    
    if summary:
        asyncio.run(send_telegram_message(summary))
        print("Xəbər Telegram-a göndərildi.")
    else:
        error_msg = "Təəssüf ki, AI servisləri müvəqqəti məşğul olduğu üçün xəbərlər emal edilə bilmədi."
        asyncio.run(send_telegram_message(error_msg))
        print("Xəta mesajı göndərildi.")

@app.route('/')
def home():
    return "Bot aktivdir və işləyir!"

if __name__ == "__main__":
    process_and_send()
    
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
