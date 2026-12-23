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


def _to_float(val) -> float:
    try:
        if isinstance(val, str):
            val = val.replace(",", ".")
        return float(val)
    except Exception:
        return 0.0


def _to_int(val) -> int:
    try:
        return int(float(val))
    except Exception:
        return 0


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
    for color in (
        "чёрный", "черный", "белый", "синий", "голубой",
        "зелёный", "зеленый", "серый", "бежевый", "розовый", "жёлтый", "желтый",
    ):
        if color in low:
            if color == "черный":
                return "чёрный"
            if color == "зеленый":
                return "зелёный"
            if color == "желтый":
                return "жёлтый"
            return color
    return ""


def _is_copy(text: str) -> bool:
    low = text.casefold()
    return any(w in low for w in COPY_WORDS)


def _clean_photo_url(url: str) -> str:
    url = _clean(url)
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("/"):
        url = "https://www.avito.ru" + url
    elif not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def _extract_photo(item: dict) -> str:
    # Перебираем все возможные поля, где Apify может отдавать фото
    keys = (
        "image_urls", "images", "photos", "imageUrls", "image",
        "photo", "mainPhoto", "imageUrl", "thumbnail", "attachments",
        "preview", "picture", "pictures",
    )
    for key in keys:
        val = item.get(key)
        if not val:
            continue
        if isinstance(val, str):
            return _clean_photo_url(val)
        if isinstance(val, dict):
            for sub in ("url", "src", "imageUrl", "fullUrl", "original", "large", "640x480"):
                if val.get(sub):
                    return _clean_photo_url(val[sub])
        if isinstance(val, list) and val:
            first = val[0]
            if isinstance(first, str):
                return _clean_photo_url(first)
            if isinstance(first, dict):
                for sub in ("url", "src", "imageUrl", "fullUrl", "original", "large", "640x480"):
                    if first.get(sub):
                        return _clean_photo_url(first[sub])
    return ""


def _normalize_url(raw_url: str, title: str, query: str) -> str:
    url = _clean(raw_url)
    if url:
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = "https://www.avito.ru" + url
        elif not url.startswith(("http://", "https://")):
            url = "https://www.avito.ru/" + url.lstrip("/")

        # Если пришла нормальная ссылка на объявление Авито (со слагом) — используем её
        parsed = urllib.parse.urlparse(url)
        path = parsed.path.rstrip("/")
        # Отсекаем битые ссылки вида /123456789 (без текста объявления)
        if "avito.ru" in parsed.netloc and path and not re.fullmatch(r"/\d+", path):
            return url

    # Запасной вариант: поиск Авито по названию товара
    search_text = title or query
    return "https://www.avito.ru/rossiya?q=" + urllib.parse.quote(search_text)


def _normalize_items(raw_items, limit: int, query: str):
    result = []
    for idx, item in enumerate(raw_items):
        if len(result) >= limit:
            break

        title = _clean(
            item.get("title") or item.get("name") or item.get("titleText") or "Без названия"
        )
        description = _clean(
            item.get("description") or item.get("body") or item.get("descriptionText") or ""
        )
        full_text = f"{title} {description}"

        price = _parse_price(
            item.get("price") or item.get("priceValue") or item.get("priceRaw")
        )

        raw_url = (
            item.get("url")
            or item.get("avito_url")
            or item.get("avitoUrl")
            or item.get("link")
            or item.get("sourceUrl")
            or item.get("detailUrl")
            or item.get("href")
            or item.get("urlPath")
            or ""
        )
        url = _normalize_url(raw_url, title, query)

        item_id = str(
            item.get("id") or item.get("itemId") or item.get("adId") or idx + 1
        )

        seller_obj = item.get("seller") if isinstance(item.get("seller"), dict) else {}
        rating = _to_float(
            item.get("sellerRating")
            or item.get("rating")
            or seller_obj.get("rating")
            or 0
        )
        reviews = _to_int(
            item.get("sellerReviews")
            or item.get("reviews")
            or item.get("reviewsCount")
            or seller_obj.get("reviewsCount")
            or seller_obj.get("reviews")
            or 0
        )

        location = item.get("location") or item.get("city") or item.get("address")
        if isinstance(location, dict):
            location = (
                location.get("name")
                or location.get("city")
                or location.get("address")
                or ""
            )
        location = _clean(location)

        result.append({
            "id": item_id,
            "name": title,
            "price": price,
            "size": _clean(item.get("size")) or _detect_size(full_text),
            "color": _clean(item.get("color")) or _detect_color(full_text),
            "seller": "личный",
            "rating": rating,
            "reviews": reviews,
            "note": description[:150] if description else title,
            "copy": bool(item.get("isCopy")) or _is_copy(full_text),
            "delivery": item.get("delivery", True),
            "city": location,
            "url": url,
            "photo_url": _extract_photo(item),
        })
    return result


def search_real_avito(query: str, limit: int = 5):
    if not APIFY_TOKEN:
        return [], "Ошибка: не задан APIFY_TOKEN"

    query = _clean(query)
    if not query:
        return [], "Пустой запрос"

    client = ApifyClient(APIFY_TOKEN)
    search_url = f"https://www.avito.ru/rossiya?q={urllib.parse.quote(query)}"

    run_input = {
        "searchQueries": [query],
        "startUrls": [{"url": search_url}],
        "maxItems": limit,
        "maxResults": limit,
        "fullDetails": True,   # важно: заставляет Apify отдавать ссылки и фото
    }

    try:
        run = client.actor(ACTOR_ID).call(run_input=run_input)

        if isinstance(run, dict):
            dataset_id = run.get("defaultDatasetId")
        else:
            dataset_id = getattr(run, "default_dataset_id", None)

        if not dataset_id:
            return [], "Apify не вернул dataset_id"

        raw_items = list(client.dataset(dataset_id).iterate_items())
        if not raw_items:
            return [], "Авито вернул 0 объявлений"

        return _normalize_items(raw_items, limit, query), None

    except Exception as e:
        return [], f"Ошибка Apify: {e}"
