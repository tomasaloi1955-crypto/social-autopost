"""Прямая проверка Telegram: валиден ли бот и доходит ли сообщение."""
import os, requests, main  # main.load_env уже отработал

token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
base = f"https://api.telegram.org/bot{token}"

me = requests.get(f"{base}/getMe", timeout=30).json()
print("getMe:", me)

r = requests.post(f"{base}/sendMessage",
                  data={"chat_id": chat,
                        "text": "Test ot social-autopost: bot rabotaet!"},
                  timeout=30).json()
print("sendMessage:", r)
