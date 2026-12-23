import os
import urllib.parse
import urllib.request
from google import genai
from google.genai import types

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _get_client():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    return genai.Client(api_key=key)


def _fetch(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
        },
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        data = r.read()
        mime = r.headers.get("Content-Type", "image/jpeg")
        if not mime.startswith("image/"):
            mime = "image/jpeg"
        return data, mime


def _download_image(url: str):
    if not url or not url.startswith(("http://", "https://")):
        return None

    # 1. Пробуем скачать напрямую
    try:
        return _fetch(url)
    except Exception:
        pass

    # 2. Через бесплатный image-прокси wsrv.nl
    try:
        proxied = "https://wsrv.nl/?url=" + urllib.parse.quote(url, safe="")
        return _fetch(proxied)
    except Exception:
        pass

    # 3. Через бесплатный CORS-прокси allorigins
    try:
        proxied = "https://api.allorigins.win/raw?url=" + urllib.parse.quote(url, safe="")
        return _fetch(proxied)
    except Exception:
        return None


def check_legit(photo_url: str, description: str) -> str:
    client = _get_client()
    if not client:
        return "Ошибка ИИ: не задан GEMINI_API_KEY"

    try:
        if not photo_url:
            return "Фото отсутствует в данных объявления."

        img = _download_image(photo_url)
        if not img:
            return "Не удалось скачать фото даже через прокси."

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
