import os
import urllib.parse
from apify_client import ApifyClient

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
ACTOR_ID = "omkar-cloud/avito-scraper"


def search_real_avito(query, limit=10):
    """Поиск объявлений на Авито через Apify."""
    if not APIFY_TOKEN:
        return [], "Ошибка: не задан APIFY_TOKEN в Render"

    try:
        client = ApifyClient(APIFY_TOKEN)

        # Запасной вариант: поиск по URL, если актор принимает startUrls
        search_url = f"https://www.avito.ru/all?q={urllib.parse.quote(query)}"
        run_input = {
            "searchQueries": [query],
            "startUrls": [{"url": search_url}],
            "maxItems": limit,
            "maxResults": limit,
        }

        run = client.actor(ACTOR_ID).call(run_input=run_input)

        dataset_id = (
            getattr(run, "default_dataset_id", None)
            or (run.get("defaultDatasetId") if isinstance(run, dict) else None)
        )
        if not dataset_id:
            return [], "Apify не вернул dataset_id"

        items = []
        for idx, item in enumerate(client.dataset(dataset_id).iterate_items()):
            if len(items) >= limit:
                break

            photos = item.get("photos") or item.get("images") or []
            photo_url = ""
            if isinstance(photos, list) and photos:
                first_photo = photos[0]
                if isinstance(first_photo, dict):
                    photo_url = first_photo.get("url") or first_photo.get("src") or ""
                else:
                    photo_url = str(first_photo)

            url = item.get("url") or item.get("link") or ""
            if not url and item.get("id"):
                url = f"https://www.avito.ru/{item['id']}"

            items.append({
                "id": str(item.get("id") or idx + 1),
                "name": item.get("title") or item.get("name") or "Без названия",
                "price": item.get("price") or 0,
                "size": item.get("size") or "",
                "color": item.get("color") or "",
                "seller": "личный",
                "rating": item.get("sellerRating") or item.get("rating") or 0,
                "reviews": item.get("sellerReviews") or item.get("reviews") or 0,
                "note": (item.get("description") or item.get("title") or "")[:120],
                "copy": False,
                "delivery": item.get("delivery", True),
                "city": item.get("location") or item.get("city") or "",
                "url": url,
                "photo_url": photo_url,
            })

        return items, None
    except Exception as e:
        return [], f"Ошибка Apify: {e}"
