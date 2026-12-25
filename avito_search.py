import os
import re
import urllib.parse
import json
import urllib.request
import urllib.error
import logging
import time

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
ACTOR_ID = os.environ.get("APIFY_ACTOR_ID", "omkar-cloud/avito-scraper")

COPY_WORDS = (
    "реплика", "копия", "1:1", "люкс", "подделка", "аналог",
    "качественная копия", "мастер копия", "реплика люкс", "фейк",
    "original quality", "top quality", "abibas",
)
MASS_WORDS = (
    "опт", "поставка", "рассрочка 0%", "trade-in", "трейд-ин",
    "магазин", "бутик", "сток", "секонд", "second hand", "stock",
    "outlet", "аутлет", "много моделей", "размеры в наличии",
    "прайс", "перекуп", "рынок", "садовод", "люблино",
)
PRIVATE_WORDS = (
    "частное", "личное", "от себя", "продам", "продаю", "своё", "свое",
)
COLOR_MAP = (
    ("красный", ("красн", "алый", "бордов", "вишн", "малин", "винн", "кирпич")),
    ("чёрный", ("черн", "чёрн")),
    ("белый", ("бел",)),
    ("синий", ("син", "голуб")),
    ("зелёный", ("зелён", "зелен")),
    ("серый", ("сер",)),
    ("бежевый", ("беж", "песоч")),
    ("розовый", ("розов",)),
    ("жёлтый", ("жёлт", "желт")),
    ("оранжевый", ("оранж",)),
    ("фиолетовый", ("фиолет",)),
    ("коричневый", ("корич",)),
    ("хаки", ("хаки",)),
)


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


def _all_photos(item):
    """Only URLs actually supplied by the source."""
    urls = []
    def visit(value):
        if isinstance(value, str):
            if value.startswith(("https://", "http://", "//")):
                url = _clean_photo_url(value)
                if url not in urls:
                    urls.append(url)
        elif isinstance(value, list):
            for part in value:
                visit(part)
        elif isinstance(value, dict):
            for key in ("url", "src", "imageUrl", "fullUrl", "original", "large", "640x480"):
                if key in value:
                    visit(value[key])
    for key in ("image_urls", "images", "photos", "imageUrls", "image", "photo", "mainPhoto", "imageUrl", "thumbnail", "attachments", "preview", "picture", "pictures"):
        visit(item.get(key))
    return urls


def _extract_params(item: dict) -> dict:
    out = {}
    for key in ("params", "parameters", "attributes", "properties", "specificParams", "details", "features"):
        val = item.get(key)
        if isinstance(val, dict):
            for k, v in val.items():
                out[str(k).casefold()] = _clean(v)
        elif isinstance(val, list):
            for el in val:
                if isinstance(el, dict):
                    k = el.get("name") or el.get("key") or el.get("title") or el.get("label")
                    v = el.get("value") or el.get("text") or el.get("val")
                    if k:
                        out[str(k).casefold()] = _clean(v)
                elif isinstance(el, str) and ":" in el:
                    k, v = el.split(":", 1)
                    out[k.strip().casefold()] = _clean(v)
    return out


def _normalize_size(raw) -> str:
    s = _clean(raw).upper()
    if not s:
        return ""
    letter = re.search(r"(?<![A-ZА-Я0-9])(XXL|XXS|XL|XS|[SML])(?![A-ZА-Я0-9])", s)
    if letter:
        return letter.group(1)
    m = re.search(r"\b(3[5-9]|4[0-9])\b", s)
    if m:
        return m.group(1)
    m = re.search(r"\b(XXS|XS|S|M|L|XL|XXL)\b", s)
    if m:
        return m.group(1)
    m = re.search(r"\b(W\d{2})\s*[/\- ]?\s*(L\d{2})\b", s)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return ""


def _detect_size(text: str, params: dict) -> str:
    for k, v in params.items():
        if "размер" in k and "продавц" not in k:
            norm = _normalize_size(v)
            if norm:
                return norm
    m = re.search(r"(?:размер(?: одежды| обуви)?|р-р\.?|eu)\s*[:№]?\s*(XXL|XXS|XL|XS|[SML]|[3-5][0-9])\b", text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"\b(XXS|XS|XL|XXL)\b", text.upper())
    if m:
        return m.group(1)
    m = re.search(r"\b(W\d{2})\s*[/\- ]?\s*(L\d{2})\b", text.upper())
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return ""


def _detect_color(text: str, params: dict) -> str:
    for k, v in params.items():
        if "цвет" in k and v:
            text = f"{v} {text}"
            break
    low = text.casefold()
    for color, roots in COLOR_MAP:
        if any(root in low for root in roots):
            return color
    return ""


def _is_copy(text: str) -> bool:
    low = text.casefold()
    return any(w in low for w in COPY_WORDS)


def _extract_seller(item: dict, full_text: str):
    raw = item.get("seller") or item.get("sellerInfo") or item.get("user") or item.get("author") or {}
    name = ""
    rating = 0.0
    reviews = 0
    explicit_type = ""

    if isinstance(raw, dict):
        name = _clean(raw.get("name") or raw.get("title") or raw.get("login") or "")
        rating = _to_float(raw.get("rating") or raw.get("score") or 0)
        reviews = _to_int(raw.get("reviewsCount") or raw.get("reviews") or raw.get("count") or 0)
        explicit_type = str(raw.get("type") or raw.get("sellerType") or raw.get("kind") or "").casefold()
        if raw.get("isPrivate") is True or raw.get("private") is True:
            explicit_type += " private"
        if raw.get("isShop") is True or raw.get("shop") is True or raw.get("isCompany") is True:
            explicit_type += " shop"
    elif isinstance(raw, str):
        name = _clean(raw)

    rating = rating or _to_float(item.get("sellerRating") or item.get("rating") or 0)
    reviews = reviews or _to_int(
        item.get("sellerReviews") or item.get("reviews") or item.get("reviewsCount") or 0
    )
    name = name or _clean(item.get("sellerName") or "")

    low_text = f"{full_text} {name}".casefold()
    if (
        "shop" in explicit_type
        or "company" in explicit_type
        or "business" in explicit_type
        or any(w in low_text for w in MASS_WORDS)
    ):
        seller_type = "массовый"
    elif "private" in explicit_type or any(w in low_text for w in PRIVATE_WORDS):
        seller_type = "личный"
    else:
        seller_type = "неизвестно"

    return name, seller_type, rating, reviews


def _extract_delivery(item: dict):
    val = item.get("delivery")
    if isinstance(val, bool):
        return val
    if isinstance(val, dict):
        if "available" in val:
            return bool(val["available"])
        if "isAvailable" in val:
            return bool(val["isAvailable"])
        if val:
            return True
    if isinstance(val, str):
        low = val.casefold()
        if "нет" in low or "false" in low:
            return False
        if "да" in low or "true" in low or "доставка" in low:
            return True
    return None


def _extract_availability(item: dict) -> str:
    for key in ("availability", "status", "state"):
        val = str(item.get(key) or "").casefold()
        if "reserved" in val or "зарезерв" in val:
            return "reserved"
        if "sold" in val or "продано" in val:
            return "sold"
    if item.get("isReserved") or item.get("reserved") or item.get("isReservedByUser"):
        return "reserved"
    if item.get("isActive") is False:
        return "sold"
    return "active"


def _normalize_url(raw_url: str, title: str, query: str) -> str:
    url = _clean(raw_url)
    if url:
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = "https://www.avito.ru" + url
        elif not url.startswith(("http://", "https://")):
            url = "https://www.avito.ru/" + url.lstrip("/")

        parsed = urllib.parse.urlparse(url)
        path = parsed.path.rstrip("/")
        if "avito.ru" in parsed.netloc and path and not re.fullmatch(r"/\d+", path):
            return url

    return "https://www.avito.ru/rossiya?q=" + urllib.parse.quote(title or query)


def _normalize_items(raw_items, limit: int, query: str):
    result = []
    for idx, item in enumerate(raw_items):
        if len(result) >= limit:
            break

        title = _clean(item.get("title") or item.get("name") or item.get("titleText") or "Без названия")
        description = _clean(item.get("description") or item.get("body") or item.get("descriptionText") or "")
        params = _extract_params(item)
        params_text = " ".join(str(v) for v in params.values() if v)
        full_text = f"{title} {description} {params_text}"

        price = _parse_price(item.get("price") or item.get("priceValue") or item.get("priceRaw"))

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

        item_id = str(item.get("id") or item.get("itemId") or item.get("adId") or idx + 1)

        seller_name, seller_type, rating, reviews = _extract_seller(item, full_text)

        location = item.get("location") or item.get("city") or item.get("address")
        if isinstance(location, dict):
            location = location.get("name") or location.get("city") or location.get("address") or ""
        location = _clean(location)

        size = _normalize_size(item.get("size")) or _detect_size(full_text, params)
        color = _detect_color(full_text, params)

        result.append({
            "id": item_id,
            "name": title,
            "price": price,
            "size": size,
            "color": color,
            "seller": seller_type,
            "seller_name": seller_name,
            "rating": rating,
            "reviews": reviews,
            "note": description[:180] if description else title,
            "copy": bool(item.get("isCopy")) or _is_copy(full_text),
            "delivery": _extract_delivery(item),
            "availability": _extract_availability(item),
            "city": location,
            "url": url,
            "photo_url": _extract_photo(item),
            "photos": _all_photos(item),
            "description": description,
            "params": params,
            "source_reviews": item.get("sellerReviewTexts") or item.get("reviewTexts") or [],
            "seller_profile": item.get("seller") or item.get("sellerInfo") or item.get("user") or item.get("author") or {},
        })
    return result


def search_real_avito(query: str, limit: int = 20, size: str = "", color: str = ""):
    if not APIFY_TOKEN:
        return [], "Ошибка: не задан APIFY_TOKEN"

    query = _clean(query)
    if not query:
        return [], "Пустой запрос"

    parts = [query]
    # Sizes and colors often appear only in listing attributes or photos.
    # Searching for literal "L" in the title can hide relevant listings.
    search_query = " ".join(p for p in parts if p)

    # Use the Apify HTTP API directly to avoid SDK version differences.
    actor = urllib.parse.quote(ACTOR_ID.replace("/", "~"), safe="~")
    base = "https://api.apify.com/v2"

    def request_json(url, data=None, timeout=65):
        req = urllib.request.Request(
            url, data=json.dumps(data).encode("utf-8") if data is not None else None,
            headers={"Authorization": "Bearer " + APIFY_TOKEN, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)

    try:
        # Start once. The API's waitForFinish limit is 60 seconds, while
        # timeout controls the lifetime of the actor itself.
        run = request_json(
            f"{base}/acts/{actor}/runs?timeout=180",
            {"searchQueries": [search_query], "maxResults": limit}
        ).get("data", {})
        run_id = run.get("id")
        deadline = time.monotonic() + 195
        while run.get("status") in ("READY", "RUNNING", "TIMING-OUT", "ABORTING"):
            if not run_id or time.monotonic() >= deadline:
                return [], "Поиск Apify не завершился вовремя"
            run = request_json(
                f"{base}/actor-runs/{urllib.parse.quote(str(run_id), safe='')}?waitForFinish=20",
                timeout=30
            ).get("data", {})
            if run.get("status") in ("READY", "RUNNING"):
                time.sleep(0.5)
        status = run.get("status")
        if status not in ("SUCCEEDED", "TIMED-OUT"):
            return [], "Статус запуска Apify: " + str(status or "неизвестен")
        dataset_id = run.get("defaultDatasetId")
        if not dataset_id:
            return [], "Apify не вернул набор данных"
        rows = request_json(f"{base}/datasets/{urllib.parse.quote(dataset_id, safe='')}/items?clean=true&limit={int(limit)}", timeout=20)
        raw_items = [x for x in rows if isinstance(x, dict)
                     and (x.get("title") or x.get("name") or x.get("titleText"))]
        if not raw_items and status == "TIMED-OUT":
            return [], "Apify не успел собрать объявления"
        if not raw_items:
            return [], "Источник не вернул карточек"
        items = _normalize_items(raw_items, limit, search_query)
        if status == "TIMED-OUT":
            for item in items:
                item["partial"] = True
        return items, None
    except urllib.error.HTTPError as e:
        logging.getLogger(__name__).warning("Apify HTTP status %s", e.code)
        return [], f"Ошибка Apify (HTTP {e.code})"
    except Exception as e:
        logging.getLogger(__name__).warning("Apify request failed: %s", type(e).__name__)
        return [], "Ошибка соединения с Apify (" + type(e).__name__ + ")"
