import os
import urllib.request
from google import genai

client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
MODEL = "gemini-3.5-flash-lite"


def _download_image(url: str):
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
            mime = r.headers.get("Content-Type", "image/jpeg")
        return data, mime
    except Exception:
        return None


def check_legit(photo_url: str, description: str) -> str:
    try:
        parts = []
        img = _download_image(photo_url)
        if img:
            from google.genai import types
            data, mime = img
            parts.append(types.Part.from_bytes(data=data, mime_type=mime))
        parts.append(
            "Ты эксперт по проверке подлинности товаров (одежда, кроссовки). "
            f"Описание: {description}. "
            "Посмотри на фото и ответь кратко, одним предложением: "
            "'похоже на оригинал', 'есть подозрения' или 'не могу определить'."
        )
        resp = client.models.generate_content(
            model=MODEL,
            contents=parts,
        )
        return (resp.text or "").strip()
    except Exception as e:
        return f"Ошибка ИИ: {e}"


def rate_seller(rating: float, reviews: int, description: str) -> str:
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
        return (resp.text or "").strip()
    except Exception as e:
        return f"Ошибка ИИ: {e}"
