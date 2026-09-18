"""Разовый тест: генерим текст и шлём ТОЛЬКО в Telegram.
Соцсети (Threads/Instagram/LinkedIn) тут НЕ трогаем — это проверка пайплайна.
Картинок нет: AI-генерация отключена 18.09.2026 (см. комментарий в main.py).
Запуск:  python test_post.py
"""
import main

print(">> Генерирую текст через Groq...")
text = main.generate_text()
print("\n--- ТЕКСТ ПОСТА ---\n" + text + "\n-------------------\n")

print(">> Отправляю в Telegram...")
main.telegram_send(text, None)
print("\n✅ Готово. Проверь свой Telegram — должен прийти текстовый пост.")
