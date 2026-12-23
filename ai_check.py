import os
import urllib.request
from google import genai
from google.genai import types

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _get_client():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    return genai.Client(api_key=key)


def _download_image(url: str):
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
                ),
                "Referer": "https://www.avito.ru/",
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
            mime = r.headers.get("Content-Type", "image/jpeg")
            if not mime.startswith("image/"):
                mime = "image/jpeg"
        return data, mime
    except Exception:
        return None


def check_legit(photo_url: str, description: str) -> str:
    client = _get_client()
    if not client:
        return "Ошибка ИИ: не задан GEMINI_API_KEY"

    try:
        if not photo_url:
            return "Фото отсутствует в данных объявления (Apify не отдал ссылку)."

        img = _download_image(photo_url)
        if not img:
            return "Ссылка на фото есть, но не удалось скачать (Авито блокирует загрузку с сервера)."

        data, mime = img
        parts = [
            types.Part.from_bytes(data=data, mime_type=mime),
            "Ты эксперт по проверке подлинности товаров (одежда, кроссовки). "
            f"Описание: {description}. Фото загружено и передано тебе. "
            "Ответь кратко, одним предложением: "
            "'похоже на оригинал', 'есть подозрения' или 'не могу определить'."
        ]

        resp = client.models.generate_content(
            model=MODEL,
            contents=parts,
        )
        return (resp.text or "").strip()[:300]
    except Exception as e:
        return f"Ошибка ИИ: {str(e)[:120]}"


def rate_seller(rating: float, reviews: int, description: str) -> str:
    client = _get_client()
    if not client:
        return "Ошибка ИИ: не задан GEMINI_API_KEY"

    try:
        prompt = (
            "Оцени надёжность продавца на маркетплейсе. "
            f"Рейтинг: {rating}, отзывов: {reviews}. Описание: {description}. "
            "Ответь одним словом: 'надёжный', 'средний' или 'высокий риск'."
        )
        resp = client.models.generate_content(
            model=MODEL,
            contents=prompt,
        )
        return (resp.text or "").strip()[:100]
    except Exception as e:
        return f"Ошибка ИИ: {str(e)[:120]}"
