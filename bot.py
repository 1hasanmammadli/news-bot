import asyncio
import requests
import time
import os
from threading import Thread
from flask import Flask
from google import genai
from telegram import Bot

app = Flask(__name__)

@app.route('/')
def home():
    return "Bot 24/7 aktivdir!"

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

NEWS_API_KEY = "4be4ce5168dc431ca9d8fc0e4147ac89"
GEMINI_API_KEY = "AQ.Ab8RN6JPr3_j81fq_y2UDqxPmgUqcNhQdB3M3vyFv9ZqPP85Dg"
TELEGRAM_BOT_TOKEN = "8658105684:AAFb5GpoY-MAJSbreqC-K1yFVl7jYGpnpXA"
TELEGRAM_CHAT_ID = "7970493889"

client = genai.Client(api_key=GEMINI_API_KEY)
bot = Bot(token=TELEGRAM_BOT_TOKEN)

def get_latest_news():
    url = f"https://newsapi.org/v2/top-headlines?language=en&pageSize=15&apiKey={NEWS_API_KEY}"
    try:
        response = requests.get(url, timeout=10).json()
        articles = response.get("articles", [])
        
        raw_text = ""
        for article in articles:
            title = article.get("title", "")
            desc = article.get("description", "")
            if title:
                raw_text += f"- Title: {title}\n  Description: {desc}\n\n"
        return raw_text
    except Exception as e:
        print(f"Xəbər gətirərkən xəta: {e}")
        return ""

def summarize_and_categorize(news_data):
    prompt = f"""
    Aşağıdakı xəbərləri oxu, vacib olanları seç, kateqoriyalara böl (məsələn: Texnologiya, İqtisadiyyat, Dünya, Siyasət) və hər kateqoriyanı bulleted list formasında Azərbaycan dilində qısa xülasə et:

    {news_data}
    """
    
    models = ["gemini-2.5-flash", "gemini-2.0-flash"]
    
    for model_name in models:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt
                )
                if response.text:
                    return response.text
            except Exception as e:
                print(f"Gemini API xətası ({model_name}, cəhd {attempt + 1}): {e}")
                time.sleep(5)
            
    return "Təəssüf ki, AI servisləri müvəqqəti məşğul olduğu üçün xəbərlər emal edilə bilmədi."

async def send_daily_news():
    print("Xəbərlər gətirilir...")
    raw_news = get_latest_news()
    if raw_news:
        print("AI xəbərləri emal edir...")
        summary = summarize_and_categorize(raw_news)
        print("Telegram-a mesaj göndərilir...")
        
        try:
            if len(summary) > 4000:
                for i in range(0, len(summary), 4000):
                    await bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=summary[i:i+4000])
            else:
                await bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=summary)
            print("Xəbərlər uğurla göndərildi!")
        except Exception as e:
            print(f"Telegram mesaj göndərmə xətası: {e}")
    else:
        print("Heç bir xəbər tapılmadı.")

async def main():
    server_thread = Thread(target=run_flask)
    server_thread.daemon = True
    server_thread.start()
    
    await send_daily_news()
    
    while True:
        await asyncio.sleep(86400)
        await send_daily_news()

if __name__ == "__main__":
    asyncio.run(main())
