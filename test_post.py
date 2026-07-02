"""Разовый тест: генерим текст + картинку и шлём ТОЛЬКО в Telegram.
Соцсети (Threads/Instagram/LinkedIn) тут НЕ трогаем — это проверка пайплайна.
Запуск:  python test_post.py
"""
import main

print(">> Генерирую текст через Groq...")
text = main.generate_text()
print("\n--- ТЕКСТ ПОСТА ---\n" + text + "\n-------------------\n")

print(">> Генерирую картинку через Pollinations (может занять до минуты)...")
image_url = main.generate_image_url(text)
print("[image] " + image_url)

print(">> Отправляю в Telegram...")
main.telegram_send(text, image_url)
print("\n✅ Готово. Проверь свой Telegram — должен прийти пост с картинкой.")
