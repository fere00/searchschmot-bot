import os
import re
import urllib.parse
from apify_client import ApifyClient

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
ACTOR_ID = os.environ.get("APIFY_ACTOR_ID", "omkar-cloud/avito-scraper")

COPY_WORDS = (
    "реплика", "копия", "1:1", "люкс", "подделка", "аналог",
    "качественная копия", "мастер копия", "реплика люкс", "фейк",
)
RED_ROOTS = ("красн", "алый", "бордов", "вишн", "малин", "винн", "кирпич")


def _clean(text) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def _parse_price(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else 0


def _detect_size(text: str) -> str:
    upper = text.upper()
    m = re.search(r"\b(3[6-9]|4[0-8])\b", upper)
    if m:
        return m.group(1)
    m = re.search(r"\b(XXS|XS|S|M|L|XL|XXL)\b", upper)
    if m:
        return m.group(1)
    return ""


def _detect_color(text: str) -> str:
    low = text.casefold()
    if any(root in low for root in RED_ROOTS):
        return "красный"
    for color in ("чёрный", "черный", "белый", "синий", "голубой", "зелёный", "зеленый",
                  "серый", "бежевый", "розовый", "жёлтый", "желтый"):
        if color in low:
            return "чёрный" if color == "черный" else ("зелёный" if color == "зеленый" else ("жёлтый" if color == "желтый" else color))
    return ""


def _is_copy(text: str) -> bool:
    low = text.casefold()
    return any(w in low for w in COPY_WORDS)


def _extract_photo(item: dict) -> str:
    photos = item.get("photos") or item.get("images") or item.get("imageUrls") or []
    if isinstance(photos, list) and photos:
        first = photos[0]
        if isinstance(first, dict):
            return first.get("url") or first.get("src") or first.get("imageUrl") or ""
        return str(first)
    return ""


def _normalize_items(raw_items, limit: int):
    result = []
    for idx, item in enumerate(raw_items):
        if len(result) >= limit:
            break

        title = _clean(item.get("title") or item.get("name") or "Без названия")
        description = _clean(item.get("description") or "")
        full_text = f"{title} {description}"

        price = _parse_price(item.get("price"))
        url = item.get("url") or item.get("link") or ""
        item_id = str(item.get("id") or item.get("itemId") or idx + 1)
        if not url and item_id.isdigit():
            url = f"https://www.avito.ru/{item_id}"

        result.append({
            "id": item_id,
            "name": title,
            "price": price,
            "size": _clean(item.get("size")) or _detect_size(full_text),
            "color": _clean(item.get("color")) or _detect_color(full_text),
            "seller": "личный",
            "rating": item.get("sellerRating") or item.get("rating") or 0,
            "reviews": item.get("sellerReviews") or item.get("reviews") or 0,
            "note": description[:150] if description else title,
            "copy": bool(item.get("isCopy")) or _is_copy(full_text),
            "delivery": item.get("delivery", True),
            "city": _clean(item.get("location") or item.get("city") or ""),
            "url": url,
            "photo_url": _extract_photo(item),
        })
    return result


def search_real_avito(query: str, limit: int = 10):
    """Поиск объявлений на Авито через Apify."""
    if not APIFY_TOKEN:
        return [], "Ошибка: не задан APIFY_TOKEN в Render"

    query = _clean(query)
    if not query:
        return [], "Пустой поисковый запрос"

    client = ApifyClient(APIFY_TOKEN)
    search_url = f"https://www.avito.ru/all?q={urllib.parse.quote(query)}"

    # Пробуем разные схемы входных данных актора
    inputs = [
        {"searchQueries": [query], "maxResults": limit, "maxItems": limit},
        {"startUrls": [{"url": search_url}], "maxItems": limit},
        {"startUrls": [search_url], "maxItems": limit},
    ]

    last_error = None
    for run_input in inputs:
        try:
            run = client.actor(ACTOR_ID).call(run_input=run_input)

            if isinstance(run, dict):
                dataset_id = run.get("defaultDatasetId")
                status = run.get("status")
            else:
                dataset_id = getattr(run, "default_dataset_id", None)
                status = getattr(run, "status", None)

            if not dataset_id:
                last_error = f"Apify не вернул dataset_id (status={status})"
                continue

            raw_items = list(client.dataset(dataset_id).iterate_items())
            if raw_items:
                return _normalize_items(raw_items, limit), None

            # Если запуск прошёл, но пусто — сохраняем причину и пробуем следующий формат
            last_error = f"Apify вернул 0 объявлений (status={status})"
        except Exception as e:
            last_error = f"Ошибка Apify: {e}"

    return [], last_error or "Авито ничего не вернул"
