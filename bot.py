import asyncio
import requests
import schedule
import time
from google import genai
from telegram import Bot

NEWS_API_KEY = "4be4ce5168dc431ca9d8fc0e4147ac89"
GEMINI_API_KEY = "AQ.Ab8RN6JPr3_j81fq_y2UDqxPmgUqcNhQdB3M3vyFv9ZqPP85Dg"
TELEGRAM_BOT_TOKEN = "8658105684:AAFb5GpoY-MAJSbreqC-K1yFVl7jYGpnpXA"
TELEGRAM_CHAT_ID = "7970493889"

client = genai.Client(api_key=GEMINI_API_KEY)
bot = Bot(token=TELEGRAM_BOT_TOKEN)

def get_latest_news():
    url = f"https://newsapi.org/v2/top-headlines?language=en&pageSize=15&apiKey={NEWS_API_KEY}"
    response = requests.get(url).json()
    articles = response.get("articles", [])
    
    raw_text = ""
    for article in articles:
        title = article.get("title", "")
        desc = article.get("description", "")
        if title:
            raw_text += f"- Title: {title}\n  Description: {desc}\n\n"
    return raw_text

def summarize_and_categorize(news_data):
    prompt = f"""
    Aşağıdakı xəbərləri oxu, vacib olanları seç, kateqoriyalara böl (məsələn: Texnologiya, İqtisadiyyat, Dünya, Siyasət) və hər kateqoriyanı bulleted list formasında Azərbaycan dilində qısa xülasə et:

    {news_data}
    """
    
    # Çat interfeysi üzərindən çağırış edirik (xəbərdarlığın qarşısını alır)
    chat = client.chats.create(model="gemini-3.6-flash")
    response = chat.send_message(prompt)
    return response.text

async def send_daily_news():
    print("Xəbərlər gətirilir...")
    raw_news = get_latest_news()
    if raw_news:
        print("AI xəbərləri emal edir...")
        summary = summarize_and_categorize(raw_news)
        print("Telegram-a mesaj göndərilir...")
        
        if len(summary) > 4000:
            for i in range(0, len(summary), 4000):
                await bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=summary[i:i+4000])
        else:
            await bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=summary)
            
        print("Xəbərlər uğurla göndərildi!")

def run_schedule():
    asyncio.run(send_daily_news())

# Dərhal yoxlamaq üçün 1 dəfə icra olunur:
run_schedule()

# Hər gün səhər 08:00-da avtomatik işləyəcək:
schedule.every().day.at("08:00").do(run_schedule)

while True:
    schedule.run_pending()
    time.sleep(60)