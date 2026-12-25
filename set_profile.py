"""Run explicitly to set the Telegram bot's public description."""
import json
import os
import urllib.request

DESCRIPTION = (
    "SearchSchmot помогает находить одежду и кроссовки на Авито. "
    "Выбирай размер, цвет и цену, сравнивай продавцов и признаки оригинальности. "
    "Сохраняй находки в избранное. Оценка ИИ не гарантирует подлинность."
)
ABOUT = "Поиск одежды и кроссовок на Авито с фильтрами и оценкой продавцов."

def call(token, method, payload):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError("Telegram API request failed")

if __name__ == "__main__":
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Сначала задай BOT_TOKEN в окружении.")
    try:
        call(token, "setMyDescription", {"description": DESCRIPTION})
        call(token, "setMyShortDescription", {"short_description": ABOUT})
    except Exception as exc:
        raise SystemExit("Не удалось обновить профиль. Тип ошибки: " + type(exc).__name__)
    print("Описание и краткое описание бота обновлены.")
